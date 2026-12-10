"""Real loopback RPC with emulated realms and Windows process ownership checks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

import raid_concurrency as runner
import test_raid_concurrency as fixtures
import windows_lab as lab


@contextmanager
def rpc_endpoint(raid,blocked,released,observations,slow=False,slow_snapshot=False):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body=self.rfile.read(int(self.headers.get("Content-Length","0")))
            if self.path=="/rpc":
                request=json.loads(body)
                name=request["params"]["char"]
                code=request["params"]["code"]
                if "units.nearby(120)" in code:
                    if slow_snapshot:
                        blocked.set()
                        observations.append(("snapshot:"+name,released.wait(timeout=3)))
                    value={"now_ms":145000,"simulation_speed":raid.speed,"guid":name,"alive":True,
                        "in_combat":True,"health":{"current":100,"max":100},"power":{},"position":{},
                        "probe_owner":raid.owner,"probe":{"owner":raid.owner,"started_ms":100000,"done":False},
                        "boss":{"guid":"boss","health":900,"max_health":1000,"in_combat":True}}
                elif "combat.log" in code:
                    observations.append((f"metrics:{raid.name}:{name}",True))
                    if slow:
                        blocked.set()
                        observations.append((name,released.wait(timeout=3)))
                    value=[{"t":110000,"kind":"melee","amount":11,
                            "src":{"guid":name},"dst":{"guid":"boss"}}]
                elif "for id in pairs" in code:
                    if not slow and not slow_snapshot:
                        observations.append(("stop_during_other_rpc",blocked.wait(timeout=2)))
                        released.set()
                    value={"owned":True}
                else:
                    self.send_error(400,"Unexpected test RPC")
                    return
                response=json.dumps({"jsonrpc":"2.0","id":1,"result":{"result":value,"script_errors":[]}}).encode()
            else:
                name=re.search(rb"teleport name ([^ ]+) ",body)
                if name:
                    observations.append((f"extract:{raid.name}:{name[1].decode()}",True))
                response=b"<ok/>"
            self.send_response(200)
            self.send_header("Content-Length",str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self,*args):
            pass

    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    server.daemon_threads=True
    thread=Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True)
    thread.start()
    try:
        raid.port=server.server_port
        raid.ports["soap"]=server.server_port
        records=lab.read_json(raid.directory/"processes.json")
        records["scenario-raid"]={"pid":os.getpid(),**lab.process_identity(os.getpid())}
        lab.write_json(raid.directory/"processes.json",records)
        yield
    finally:
        released.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


@unittest.skipUnless(os.name=="nt","Native Windows process and listener ownership")
class RaidCleanupIoTests(unittest.TestCase):
    def test_slow_metric_rpc_does_not_block_the_other_realms_native_stop_request(self):
        fixture=fixtures.RaidConcurrencyTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        raids=[fixture.raid(),fixture.raid("test-b",2)]
        blocked,released=Event(),Event()
        publisher_entered=Event()
        observations=[]
        for raid in raids:
            raid.cleanup_needed=raid.armed=True
            raid.window=runner.GameDeadline(100000,60,raid.speed,raid.name)
        raids[0].snapshot=Mock(return_value=fixture.sample(raids[0],145000))
        def snapshot():
            if raids[1].snapshot.call_count>1:
                self.assertTrue(blocked.wait(timeout=2))
                self.assertTrue(publisher_entered.wait(timeout=2))
                return fixture.sample(raids[1],145000)
            return fixture.sample(raids[1],144000)
        raids[1].snapshot=Mock(side_effect=snapshot)
        report={"realms":{r.name:{} for r in raids},"samples":[],"simultaneous_combat":False}
        pending={}
        publishing_overlaps=[]
        def publish(*args):
            publisher_entered.set()
            publishing_overlaps.append(released.wait(timeout=2))
        with rpc_endpoint(raids[0],blocked,released,observations,slow=True), \
             rpc_endpoint(raids[1],blocked,released,observations), \
             ThreadPoolExecutor(max_workers=2) as pool,patch.object(lab,"write_json",side_effect=publish):
            try:
                runner.observe_raids(raids,report,fixture.root,pool,pending)
            finally:
                runner.cleanup_raids(raids,report,pending)
                released.set()
        self.assertTrue(blocked.is_set())
        self.assertTrue(observations)
        self.assertTrue(all(overlapped for _,overlapped in observations),observations)
        self.assertEqual(sum(name=="stop_during_other_rpc" for name,_ in observations),2)
        self.assertTrue(publishing_overlaps and all(publishing_overlaps))
        extracted=[index for index,(name,_) in enumerate(observations) if name.startswith("extract:"+raids[0].name+":")]
        metrics=[index for index,(name,_) in enumerate(observations) if name.startswith("metrics:"+raids[0].name+":")]
        self.assertEqual(len(extracted),2)
        self.assertLess(max(extracted),min(metrics),"Owned actors must be extracted before slow metric RPCs start")
        self.assertTrue(all(r.done and not r.cleanup_errors for r in raids),report)
        self.assertEqual(raids[0].snapshot.call_count,1)
        self.assertEqual(raids[1].snapshot.call_count,2)
        for raid in raids:
            for actor in raid.actors:
                self.assertEqual(raid.metrics[actor["Char"]]["boss_damage"],11)
                self.assertTrue(raid.metrics[actor["Char"]]["endpoint_verified"])
            self.assertEqual(raid.extraction["kind"],"administrative")
            self.assertEqual(set(raid.extraction["acknowledged"]),{a["Char"] for a in raid.actors})

    def test_slow_snapshot_rpc_does_not_block_the_other_realms_stop_request(self):
        fixture=fixtures.RaidConcurrencyTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        raids=[fixture.raid(),fixture.raid("test-b",2)]
        blocked,released=Event(),Event()
        observations=[]
        for raid in raids:
            raid.cleanup_needed=raid.armed=True
            raid.window=runner.GameDeadline(100000,60,raid.speed,raid.name)
        report={"realms":{r.name:{} for r in raids},"samples":[],"simultaneous_combat":False}
        pending={}
        with rpc_endpoint(raids[0],blocked,released,observations,slow_snapshot=True), \
             rpc_endpoint(raids[1],blocked,released,observations), \
             ThreadPoolExecutor(max_workers=2) as pool,patch.object(lab,"write_json"):
            try:
                runner.observe_raids(raids,report,fixture.root,pool,pending)
            finally:
                runner.cleanup_raids(raids,report,pending)
                released.set()
        self.assertTrue(observations)
        self.assertTrue(all(overlapped for _,overlapped in observations),observations)
        self.assertEqual(sum(name=="stop_during_other_rpc" for name,_ in observations),2)
        self.assertTrue(any(name.startswith("snapshot:") for name,_ in observations))
        self.assertTrue(all(r.done and not r.cleanup_errors for r in raids),report)
        self.assertFalse(report["simultaneous_combat"],"Delayed acknowledgements must not invent an overlap")
        for raid in raids:
            self.assertEqual(report["sampling"]["observations"][raid.name],1)
            self.assertEqual(raid.metrics["Tank"]["boss_damage"],11)


if __name__=="__main__":
    unittest.main()
