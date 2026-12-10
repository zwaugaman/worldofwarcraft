"""Bounded two-realm raid infrastructure test with native packet evidence.

Prepare both raids first, then:
  python scripts/raid_concurrency.py run --instances default raid-b --seconds 45
Reports preserve pre-cleanup combat. Recovery restores only these scenario actors.
"""
from __future__ import annotations

import argparse
import base64
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
import contextlib
from contextvars import ContextVar, copy_context
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import subprocess
import sys
from threading import Event, Lock
import time
import uuid
from xml.sax.saxutils import escape

import windows_lab as lab

_actor_callback=ContextVar("raid_actor_callback",default=False)


class GameDeadline:
    """Observed simulation time decides completion; real time only detects hangs."""
    def __init__(self, start_ms, seconds, speed, label):
        self.start_ms = self.last_ms = self.timestamp(start_ms)
        self.seconds = float(seconds)
        self.speed = lab.simulation_speed(speed)
        self.label = label
        self.wall_start = time.monotonic()
        self.wall_timeout = max(10, 2 * self.seconds / self.speed + 15)
        self.wall_deadline = self.wall_start + self.wall_timeout

    @staticmethod
    def timestamp(value):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise RuntimeError(f"Invalid observed game timestamp: {value!r}")
        return value

    def expired(self, now_ms):
        now_ms = self.timestamp(now_ms)
        if now_ms < self.last_ms:
            raise RuntimeError(f"{self.label}: game clock moved backwards")
        self.last_ms = now_ms
        if time.monotonic() >= self.wall_deadline:
            raise TimeoutError(f"{self.label}: wall watchdog expired after {self.wall_timeout:g}s")
        return (now_ms - self.start_ms) >= self.seconds * 1000

    def evidence(self):
        return {"game_seconds": (self.last_ms - self.start_ms) / 1000,
                "wall_seconds": time.monotonic() - self.wall_start,
                "speed": self.speed, "wall_timeout": self.wall_timeout}


class Raid:
    """All routing is immutable per realm; no process-global world selection."""
    def __init__(self,name):
        self.name=lab.instance_name(name)
        self.directory=lab.DEFAULT_LAB if name=="default" else lab.INSTANCES/name
        self.path=self.directory/"scenarios/raid"
        self.state=lab.read_json(self.path/"state.json")
        self.plan=lab.read_json(self.path/"plan.json")
        self.actors=self.plan["scenario"]["Agents"]
        self.roles=self.plan["roles"]
        self.ports=lab.DEFAULT_PORTS.copy() if name=="default" else lab.read_json(self.directory/"instance.json")["ports"]
        self.port=self.state["rpc_port"]
        self.viewer=f'http://127.0.0.1:{self.state["viewer_port"]}/command'
        self.probe_start=None
        self.done=False
        self.armed=False
        self.owner=uuid.uuid4().hex
        self.cleanup_needed=False
        self.cleanup_errors=[]
        self.metrics={}
        self.extraction={}
        self.end=None
        self.last_snapshot=None
        self.io_deadline=None
        self.timing={}
        self._actor_pool=None
        self._actor_scopes=0
        self._actor_lock=Lock()
        self.rpc_preflight_retries=deque(maxlen=50)

    def verify_rpc_owner(self):
        """Retry local ownership observations only, before sending any RPC bytes."""
        path=self.directory/"processes.json"
        expected=lab.read_json(path)["scenario-raid"]
        if not lab.valid_process_record(expected):raise RuntimeError(f"{self.name}: invalid scenario process owner")
        until=time.monotonic()+min(2.0,lab.time_budget(2.0))
        observations=[]
        while True:
            current=lab.read_json(path).get("scenario-raid")
            if not current or any(current.get(key)!=expected.get(key) for key in ("pid","created","exe")):
                raise RuntimeError(f"{self.name}: scenario process identity changed before RPC")
            is_owned=lab.record_owned(expected)
            listener=lab.listener_pid(self.port)
            observations.append({"owned":is_owned,"listener_pid":listener})
            if listener is not None and listener!=expected["pid"]:
                raise RuntimeError(f"{self.name}: scenario RPC port belongs to another process")
            if is_owned and listener==expected["pid"]:
                if len(observations)>1:
                    self.rpc_preflight_retries.append({"process":expected,"port":self.port,
                        "observations":observations,"recovered":True,"request_sent_before_recovery":False})
                return expected
            if not is_owned:
                identity=lab.process_identity(expected["pid"])
                if identity and not lab.record_matches_identity(expected,identity):
                    raise RuntimeError(f"{self.name}: native process identity does not match scenario owner")
            remaining=min(until-time.monotonic(),lab.time_budget(2.0))
            if remaining<=0:
                error=RuntimeError(f"{self.name}: owned scenario RPC is unavailable")
                error.preflight={"process":expected,"port":self.port,"observations":observations,
                    "recovered":False,"request_sent":False}
                self.rpc_preflight_retries.append(error.preflight)
                raise error
            time.sleep(min(.05,remaining))

    def rpc(self,method,params=None):
        with lab.deadline_scope(self.io_deadline):
            self.verify_rpc_owner()
            status,body=lab.local_http("POST",self.port,"/rpc",
                body=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params or {}}).encode(),
                headers={"Content-Type":"application/json"},timeout=15)
            if status!=200:
                raise RuntimeError(f"{self.name}: scenario RPC returned HTTP {status}")
            result=json.loads(body)
            if not isinstance(result,dict) or not ("error" in result or "result" in result):
                raise RuntimeError(f"{self.name}: invalid scenario RPC reply")
            if "error" in result:
                raise RuntimeError(f'{self.name}: {result["error"]}')
            return result["result"]

    def lua(self,name,code):
        result=self.rpc("script.eval",{"char":name,"code":code})
        if result.get("script_errors"):
            raise RuntimeError(f'{self.name}/{name}: {result["script_errors"]}')
        return result.get("result")

    @contextlib.contextmanager
    def actor_workers(self):
        """Reuse a bounded actor pool for this scope, including nested scopes."""
        with self._actor_lock:
            if self._actor_pool is None:
                self._actor_pool=ThreadPoolExecutor(max_workers=min(10,max(1,len(self.actors))),
                    thread_name_prefix=f"raid-{self.name}")
            self._actor_scopes+=1
        try:
            yield
        finally:
            with self._actor_lock:
                self._actor_scopes-=1
                if not self._actor_scopes:
                    pool,self._actor_pool=self._actor_pool,None
                    pool.shutdown(wait=True)

    def _map_actors(self,fn):
        # An actor callback can query another group. Submitting it back into
        # an occupied actor pool would deadlock when every outer actor does so.
        if _actor_callback.get():
            caller=copy_context()
            return [caller.copy().run(fn,actor) for actor in self.actors]
        caller=copy_context()
        def invoke(actor):
            def call():
                token=_actor_callback.set(True)
                try:
                    return fn(actor)
                finally:
                    _actor_callback.reset(token)
            # One context per invocation: a Context cannot run concurrently.
            return caller.copy().run(call)
        with self.actor_workers():
            futures=[]
            try:
                for actor in self.actors:
                    futures.append(self._actor_pool.submit(invoke,actor))
                return [future.result() for future in futures]
            finally:
                # Reuse must not let a failed batch leave running callbacks
                # behind while its caller starts cleanup or another batch.
                running=[future for future in futures if not future.cancel() and not future.done()]
                if running:
                    wait(running)

    def each(self,fn):
        return dict(zip((a["Char"] for a in self.actors),self._map_actors(fn)))

    def collect(self,fn,stage):
        """Attempt every actor, retaining successes even if another RPC fails."""
        def attempt(actor):
            try:
                return actor["Char"],fn(actor),None
            except Exception as error:
                return actor["Char"],None,{"stage":stage,"character":actor["Char"],
                    "error":str(error),"error_type":type(error).__name__}
        values=self._map_actors(attempt)
        return ({name:value for name,value,error in values if error is None},
                [error for _,_,error in values if error is not None])

    def snapshot(self,allow_partial=False):
        code=('local boss=nil for _,u in ipairs(units.nearby(120)) do if u.entry==15956 then boss=u; break end end '
              'return {now_ms=now(),simulation_speed=simulation_speed(),guid=me.guid(),alive=me.alive(),'
              'health=me.health(),power=me.power(),position=me.position(),in_combat=me.in_combat(),'
              'boss=boss,probe=concurrency_probe_state,probe_owner=concurrency_probe_owner}')
        actors,errors=self.collect(lambda a:self.lua(a["Char"],code),"snapshot")
        result={"realm":self.name,"wall_time":time.time(),"boss":next((a["boss"] for a in actors.values() if a.get("boss")),None),
                "actors":actors,"errors":errors}
        self.last_snapshot=result
        if errors and not allow_partial:
            raise RuntimeError(f"{self.name}: snapshot failed: {errors}")
        return result

    def game_ms(self,sample):
        return GameDeadline.timestamp(sample["actors"][self.actors[0]["Char"]]["now_ms"])

    def pause(self):
        time.sleep(min(.25,.5/self.speed))

    def soap(self,command):
        envelope=('<?xml version="1.0"?><SOAP-ENV:Envelope xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:ns1="urn:AC"><SOAP-ENV:Body><ns1:executeCommand><command>'+escape(command)+
            '</command></ns1:executeCommand></SOAP-ENV:Body></SOAP-ENV:Envelope>')
        with lab.deadline_scope(self.io_deadline):
            status,body=lab.local_http("POST",self.ports["soap"],"/",body=envelope.encode(),
                headers={"Content-Type":"text/xml","Authorization":"Basic "+base64.b64encode(b"leeroyadmin:leeroyadmin").decode()},timeout=20)
            if status!=200:
                raise RuntimeError(f"{self.name}: SOAP returned HTTP {status}")
            return body.decode()

    def prepare(self,seconds):
        before=self.snapshot()
        self.baseline=before
        self.begin_ms=self.game_ms(before)
        speeds={lab.simulation_speed(a["simulation_speed"]) for a in before["actors"].values()}
        if len(speeds)!=1:
            raise RuntimeError(f"{self.name}: actors disagree about simulation speed")
        self.speed=speeds.pop()
        self.seconds=seconds
        if not before["boss"] or before["boss"]["health"]!=before["boss"]["max_health"]:
            raise RuntimeError(f"{self.name}: expected a fresh, visible boss")
        if any(not a["alive"] or a["in_combat"] or a["health"]["current"]!=a["health"]["max"] for a in before["actors"].values()):
            raise RuntimeError(f"{self.name}: raid must be alive, healthy and out of combat")
        boss=before["boss"]["guid"]
        self.boss=boss
        owner=json.dumps(self.owner)
        position=('if concurrency_probe_owner then error("raid probe already owned") end; '
                  'for _,t in ipairs(task.list()) do if t.state~="done" and t.state~="failed" and t.state~="stopped" '
                  'then error("actor has an active task: "..t.name) end end; '
                  'concurrency_probe_owner='+owner+'; concurrency_probe_owned_tasks={}; '
                  'concurrency_position_result=nil; local id=task.spawn("concurrency_position",function() '
                  'concurrency_position_result=act.approach{unit='+json.dumps(boss)+',range=35,timeout=15}; end); '
                  'concurrency_probe_owned_tasks[id]=true; return true')
        # An RPC can execute before its acknowledgement is lost. Track ownership
        # before sending the first mutating request, including partial preparation.
        self.cleanup_needed=True
        window=GameDeadline(self.begin_ms,25,self.speed,f"{self.name} preposition")
        self.io_deadline=window.wall_deadline
        self.each(lambda a:self.lua(a["Char"],position))
        while True:
            values=self.each(lambda a:self.lua(a["Char"],"return {now_ms=now(),position=concurrency_position_result}"))
            if window.expired(values[self.actors[0]["Char"]]["now_ms"]):
                raise TimeoutError(f"{self.name}: preposition exceeded 25 game seconds")
            positions=[v.get("position") for v in values.values()]
            if all(v and v.get("ok") for v in positions):
                break
            if any(v and not v.get("ok") for v in positions):
                raise RuntimeError(f"{self.name}: preposition failed: {values}")
            self.pause()
        self.timing["preposition"]=window.evidence()
        self.io_deadline=time.monotonic()+max(15,15/self.speed+10)
        script=(lab.ROOT/"scripts/raid_probe.lua").read_text(encoding="utf-8")
        main=self.actors[0]["Char"]
        def arm(actor):
            name=actor["Char"]
            config=(f'if concurrency_probe_owner~={owner} then error("probe ownership changed") end; '
                    'local previous={} for _,t in ipairs(task.list()) do previous[t.id]=true end; '
                    f'concurrency_probe_config={{role={json.dumps(self.roles[name])},boss={json.dumps(boss)},'
                    f'main={str(name==main).lower()},seconds={seconds},go=false}}; ')
            capture=(' end); for _,t in ipairs(task.list()) do if not previous[t.id] then '
                     'concurrency_probe_owned_tasks[t.id]=true end end; '
                     'if not ok then error(err) end; concurrency_probe_state.owner='+owner+'; return true')
            return self.lua(name,config+'local ok,err=pcall(function() '+script+capture)
        self.each(arm)
        self.armed=True
        self.io_deadline=None
        return before

    def go(self):
        self.probe_start=time.time()
        self.io_deadline=time.monotonic()+15
        values=self.each(lambda a:self.lua(a["Char"],
            'if concurrency_probe_owner~='+json.dumps(self.owner)+' then error("probe ownership changed") end; '
            'concurrency_probe_config.go=true; return {now_ms=now()}'))
        self.start_ms=min(GameDeadline.timestamp(value["now_ms"]) for value in values.values())
        self.window=GameDeadline(self.start_ms,self.seconds+15,self.speed,f"{self.name} combat")
        self.io_deadline=self.window.wall_deadline

    def window_complete(self,sample):
        expired=self.window.expired(self.game_ms(sample))
        completed=[]
        for actor in self.actors:
            state=sample["actors"][actor["Char"]]
            if state.get("probe_owner")!=self.owner:
                raise RuntimeError(f"{self.name}/{actor['Char']}: probe ownership changed")
            probe=state.get("probe") or {}
            start=probe.get("started_ms")
            completed.append(bool(probe.get("done") or (start is not None and
                GameDeadline.timestamp(state["now_ms"])-GameDeadline.timestamp(start)>=self.seconds*1000)))
        self.timing["combat"]=self.window.evidence()
        if all(completed):
            return True
        if expired:
            raise TimeoutError(f"{self.name}: probe did not start/finish within its game-time watchdog")
        return False

    def finish(self,sample=None):
        if self.done:
            return
        self.io_deadline=time.monotonic()+30
        try:
            self.end=sample if sample is not None else self.snapshot(allow_partial=True)
            self.cleanup_errors.extend(self.end.get("errors",[]))
        except Exception as error:
            self.end={**(self.last_snapshot or {"actors":{}}),"snapshot_unconfirmed":True}
            self.cleanup_errors.append({"stage":"snapshot","error":str(error),"error_type":type(error).__name__})
        stop=('if concurrency_probe_owner~='+json.dumps(self.owner)+' then return {owned=false} end; '
              'for id in pairs(concurrency_probe_owned_tasks or {}) do task.stop(id) end; '
              'combat.stop(); spells.stop_casting(); spells.stop_auto_repeat(); '
              'concurrency_probe_owner=nil; concurrency_probe_owned_tasks=nil; return {owned=true}')
        stopped,errors=self.collect(lambda a:self.lua(a["Char"],stop),"stop_tasks")
        self.cleanup_errors.extend(errors)
        if self.armed:
            for name,value in stopped.items():
                if not isinstance(value,dict) or value.get("owned") is not True:
                    self.cleanup_errors.append({"stage":"stop_tasks","character":name,
                        "error":"Probe ownership changed; the actor was left untouched","error_type":"OwnershipError"})
        # The measured endpoint is already frozen. Extract owned actors before
        # slow diagnostics can leave them fighting without their probe scripts.
        self.io_deadline=time.monotonic()+30
        owned_names={name for name,value in stopped.items() if isinstance(value,dict) and value.get("owned")}
        extracted,errors=self.collect(lambda a:self.soap(f'teleport name {a["Char"]} Stormwind')
            if a["Char"] in owned_names else None,"teleport")
        self.extraction={"kind":"administrative","after_measured_window":True,
            "attempted":[a["Char"] for a in self.actors if a["Char"] in owned_names],
            "acknowledged":[name for name in extracted if name in owned_names],"errors":errors}
        self.cleanup_errors.extend(errors)
        self.io_deadline=time.monotonic()+30
        def measure(actor):
            name=actor["Char"]
            state=self.end["actors"].get(name,{})
            probe=state.get("probe") or {}
            mine=probe.get("owner")==self.owner and probe.get("started_ms") is not None
            begin=GameDeadline.timestamp(probe["started_ms"] if mine else self.begin_ms)
            end=GameDeadline.timestamp(state.get("now_ms",begin))
            if mine:
                end=min(end,begin+self.seconds*1000,GameDeadline.timestamp(probe.get("ended_ms",end)))
            entries=self.lua(name,f"return combat.log({begin})") or []
            baseline=getattr(self,"baseline",{}).get("actors",{}).get(name,{})
            guid=state.get("guid",baseline.get("guid"))
            if not guid:
                raise RuntimeError(f"{self.name}/{name}: no confirmed character identity for metrics")
            measured=[e for e in entries if isinstance(e,dict) and type(e.get("t")) in (int,float) and begin<=e["t"]<=end]
            own=[e for e in measured if e.get("src",{}).get("guid")==guid]
            return {"damage":sum(e.get("amount",0) for e in own if e.get("kind") in ("melee","spell","dot")),
                "boss_damage":sum(e.get("amount",0) for e in own if e.get("kind") in ("melee","spell","dot") and e.get("dst",{}).get("guid")==self.boss),
                "healing":sum(e.get("amount",0) for e in own if e.get("kind") in ("heal","hot")),
                "alive_at_end":state.get("alive"),"endpoint_verified":"alive" in state and not self.end.get("snapshot_unconfirmed",False),
                "measured_start_ms":begin,"measured_end_ms":end,"excluded_entries":len(entries)-len(measured),"combat_log":entries}
        self.metrics,errors=self.collect(measure,"metrics")
        self.cleanup_errors.extend(errors)
        self.done=True
        self.io_deadline=None


def restore_guard(owner):
    return ('if concurrency_probe_owner and concurrency_probe_owner~='+json.dumps(owner)+
        ' then error("another controller owns this actor") end; '
        'local owned=concurrency_probe_owned_tasks or {}; for _,t in ipairs(task.list()) do '
        'if t.state~="done" and t.state~="failed" and t.state~="stopped" and '
        '(concurrency_probe_owner~='+json.dumps(owner)+' or not owned[t.id]) then '
        'error("another controller has an active task: "..t.name) end end; return true')


def restore(name,output,probe_owner=None):
    from scenario import Scenario
    lab.select_instance(name)
    with lab.file_lock(lab.LAB/".operation.lock",timeout=15):
        scenario=Scenario("raid")
        if probe_owner is not None:
            # Validate every actor before any administrative recovery command.
            for char in scenario.names:
                scenario.lua(char,restore_guard(probe_owner))
        for char in scenario.names:
            lab.soap(f"revive {char}")
        scenario.stop()
        scenario.tool("apply",scenario.path,"--hub","--position-only","--restore")
        scenario.start()
        scenario.stage_raid()
        result=scenario.status()
        if not result["live_verified"] or any(not c["alive"] or c["health"]["current"]!=c["health"]["max"] for c in result["characters"].values()):
            raise RuntimeError(f"{name}: restoration was not verified")
        lab.write_json(Path(output),{"restored":True,"instance":name,"viewer":result["viewer"],"recorded_at":result["recorded_at"]})


def finish_raid(raid,sample=None):
    """One cleanup attempt per realm, with failures retained for recovery."""
    try:
        if raid.cleanup_needed and not raid.done:
            if sample is None:
                raid.finish()
            else:
                raid.finish(sample)
    except (Exception,KeyboardInterrupt) as error:
        raid.cleanup_errors.append({"stage":"finish","error":str(error) or type(error).__name__,
                                    "error_type":type(error).__name__})
    finally:
        if raid.cleanup_needed:
            raid.done=True


def join_cleanup(raid,future):
    try:
        future.result()
    except (Exception,KeyboardInterrupt) as error:
        detail={"stage":"finish","error":str(error) or type(error).__name__,"error_type":type(error).__name__}
        if detail not in raid.cleanup_errors:
            raid.cleanup_errors.append(detail)
    finally:
        if raid.cleanup_needed:
            raid.done=True


def cleanup_raids(raids,report,pending=None):
    """Join existing jobs or start cleanup independently for every affected realm."""
    pending=pending or {}
    def finish(raid):
        future=pending.get(raid.name)
        if future is None:
            finish_raid(raid)
        else:
            # Never race a second finish against a job already stopping actors.
            join_cleanup(raid,future)
    if all(r.done or not r.cleanup_needed for r in raids) and all(f.done() for f in pending.values()):
        for raid in raids:
            finish(raid)
    else:
        with ThreadPoolExecutor(max_workers=len(raids)) as pool:
            list(pool.map(finish,raids))
    for raid in raids:
        result=report["realms"][raid.name]
        result.update(combat_end=raid.end,metrics=raid.metrics,cleanup_errors=raid.cleanup_errors,
                      timing=raid.timing,cleanup_attempted=raid.cleanup_needed,administrative_extraction=raid.extraction)
        if hasattr(raid,"baseline"):
            result["baseline"]=raid.baseline
    report["combat_ended_at"]=datetime.now(timezone.utc).isoformat()


class ObservationLog:
    """Bounded, coalesced progress; slow report readers never hold up control."""
    def __init__(self,raids,max_samples=256,max_age=1.0):
        self.names=tuple(r.name for r in raids)
        self.active=set(self.names)
        self.history=deque(maxlen=max_samples)
        self.max_age=max_age
        self.latest={}
        self.counts={name:0 for name in self.names}
        self.dropped=0
        self.overlap=False
        self.errors=[]
        self.error=None
        self.lock=Lock()
        self.changed=Event()
        self.stop=Event()

    def record(self,raid,sample,started,finished,complete):
        with self.lock:
            self.counts[raid.name]+=1
            self.latest[raid.name]=(sample,started,finished)
            if complete:
                self.active.discard(raid.name)
            fresh=(len(self.latest)==len(self.names) and len(self.active)==len(self.names) and
                   all(0<=finished-begin<=self.max_age for _,begin,_ in self.latest.values()))
            batch=[self.latest[name][0] for name in self.names] if fresh else [sample]
            if fresh and all(s.get("boss") and s["boss"]["in_combat"] and
                    s["boss"]["health"]<s["boss"]["max_health"] for s in batch):
                self.overlap=True
            if len(self.history)==self.history.maxlen:
                self.dropped+=1
            self.history.append(batch)
        self.changed.set()

    def fail(self,raid,error):
        with self.lock:
            if self.error is None:
                self.error=error
            self.errors.append({"realm":raid.name,"error":str(error) or type(error).__name__,
                                "error_type":type(error).__name__})
        self.stop.set()
        self.changed.set()

    def ending(self,raid):
        with self.lock:
            self.active.discard(raid.name)
        self.changed.set()

    def apply(self,report):
        with self.lock:
            report["samples"]=list(self.history)
            report["simultaneous_combat"]=report.get("simultaneous_combat",False) or self.overlap
            report["sampling"]={"retention_limit":self.history.maxlen,"retained_batches":len(self.history),
                "dropped_batches":self.dropped,"observations":dict(self.counts),"overlap_max_age_seconds":self.max_age}
            report["observation_errors"]=list(self.errors)
            return self.error


def supervise_raid(raid,observations):
    """A realm owns its snapshot, deadline and cleanup sequence on one worker."""
    with raid.actor_workers():
        endpoint=None
        try:
            while not observations.stop.is_set():
                started=time.monotonic()
                sample=raid.snapshot()
                complete=raid.window_complete(sample)
                observations.record(raid,sample,started,time.monotonic(),complete)
                if complete:
                    endpoint=sample
                    break
                raid.pause()
        except (Exception,KeyboardInterrupt) as error:
            observations.fail(raid,error)
        finally:
            observations.ending(raid)
            finish_raid(raid,endpoint)
            observations.changed.set()


def observe_raids(raids,report,directory,pool,pending):
    """Each realm keeps advancing while another snapshot or report write waits."""
    observations=ObservationLog(raids)
    next_publish=0
    try:
        for raid in raids:
            pending[raid.name]=pool.submit(supervise_raid,raid,observations)
        while True:
            observations.changed.wait(timeout=.25)
            observations.changed.clear()
            for raid in raids:
                future=pending[raid.name]
                if future.done() and not raid.done:
                    join_cleanup(raid,future)
            error=observations.apply(report)
            if error is not None:
                raise error
            done=all(f.done() for f in pending.values())
            now=time.monotonic()
            if now>=next_publish or done:
                lab.write_json(directory/"report.json",report)
                next_publish=now+1.0
            if done:
                break
    finally:
        observations.stop.set()
        # Join every worker before restoring fixtures or releasing realm locks.
        # Cleanup remains local to each supervisor, even while publishing waits.
        cleanup_raids(raids,report,pending)
        observations.apply(report)


def recover_raid(raid,directory):
    output=directory/(raid.name+"-restored.json")
    with (directory/(raid.name+"-restore.log")).open("w",encoding="utf-8") as log:
        subprocess.run([sys.executable,"-X","utf8",str(Path(__file__).resolve()),"restore","--instance",raid.name,
                        "--probe-owner",raid.owner,"--output",str(output)],
            cwd=lab.ROOT,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180,**lab.hidden_process_options())
    result=lab.read_json(output)
    if not isinstance(result,dict) or result.get("restored") is not True or result.get("instance")!=raid.name:
        raise RuntimeError(f"{raid.name}: restoration result was not confirmed")
    return result


def recover_raids(raids,directory):
    def attempt(raid):
        if not raid.cleanup_needed:
            return {"instance":raid.name,"restored":False,"skipped":True,"reason":"No probe commands were issued"}
        try:
            return recover_raid(raid,directory)
        except (Exception,KeyboardInterrupt) as error:
            return {"instance":raid.name,"restored":False,"error":str(error) or type(error).__name__,
                    "error_type":type(error).__name__}
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(attempt,raids))


def run(names,seconds):
    if len(names)!=2 or type(seconds) not in (int,float) or not math.isfinite(seconds) or not 15<=seconds<=60:
        raise ValueError("Select two independent realms and a window of 15..60 game seconds")
    stamp=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8]
    directory=lab.DEFAULT_LAB/"concurrency"/stamp
    directory.mkdir(parents=True,exist_ok=True)
    raids=[Raid(name) for name in names]
    if len({r.directory.resolve() for r in raids})!=2:
        raise RuntimeError("Select two independent realms")
    services={r.name:lab.read_json(r.directory/"processes.json") for r in raids}
    pids=[services[r.name]["world"]["pid"] for r in raids]
    mysql_pids=[services[r.name]["mysql"]["pid"] for r in raids]
    all_ports=[set(r.ports.values())|{r.port,r.state["viewer_port"]} for r in raids]
    if len(set(pids))!=2 or len(set(mysql_pids))!=2 or all_ports[0]&all_ports[1]:
        raise RuntimeError("Realm processes and ports are not isolated")
    report={"started_at":datetime.now(timezone.utc).isoformat(),"seconds_per_raid":seconds,
        "duration_unit":"game_seconds","report_errors":[],
        "controllers":"bounded Lua scripts; no LLM controllers", "realms":{},"samples":[],
        "process_isolation":True,"database_isolation":True,"port_isolation":True,"exclusive_damage_isolation":False,"simultaneous_combat":False}
    for r in raids:
        report["realms"][r.name]={"ports":r.ports,"scenario_rpc":r.port,"viewer":r.viewer,
            "world_pid":services[r.name]["world"]["pid"],"mysql_pid":services[r.name]["mysql"]["pid"],
            "clock":str(r.directory/"simulation/clock.state"),"directory":str(r.directory)}
    lab.write_json(directory/"report.json",report)
    interrupted=False
    try:
        with contextlib.ExitStack() as locks:
            for raid in sorted(raids,key=lambda r:str(r.directory)):
                locks.enter_context(lab.file_lock(raid.directory/".operation.lock",timeout=15))
            for raid in raids:
                locks.enter_context(raid.actor_workers())
            finishers=locks.enter_context(ThreadPoolExecutor(max_workers=len(raids)))
            pending={}
            try:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    baselines=list(pool.map(lambda r:r.prepare(seconds),raids))
                for r,before in zip(raids,baselines):
                    report["realms"][r.name]["baseline"]=before
                raids[0].go()
                first=raids[0]
                pull=GameDeadline(first.start_ms,min(22,seconds),first.speed,f"{first.name} first damage")
                first.io_deadline=min(first.io_deadline,pull.wall_deadline)
                while True:
                    samples=[r.snapshot() for r in raids]
                    if pull.expired(first.game_ms(samples[0])):
                        raise TimeoutError("First raid did not damage the boss within the game-time pull deadline")
                    if samples[0]["boss"] and samples[0]["boss"]["health"]<baselines[0]["boss"]["health"]:
                        report["exclusive_damage_isolation"]=bool(samples[1]["boss"] and
                            samples[1]["boss"]["health"]==baselines[1]["boss"]["health"] and
                            all(not c["in_combat"] for c in samples[1]["actors"].values()))
                        report["exclusive_damage_sample"]=samples
                        first.timing["first_damage"]=pull.evidence()
                        break
                    first.pause()
                first.io_deadline=first.window.wall_deadline
                raids[1].go()
                print("Both raid probes are running concurrently.",flush=True)
                observe_raids(raids,report,directory,finishers,pending)
            finally:
                cleanup_raids(raids,report,pending)
    except (Exception,KeyboardInterrupt) as error:
        report["error"]=str(error) or type(error).__name__
        report["error_type"]=type(error).__name__
        interrupted=isinstance(error,KeyboardInterrupt)
    # Persist failures and combat before recovery, but disk I/O cannot veto the
    # independent restore attempts after a partially successful preparation.
    try:
        lab.write_json(directory/"report.json",report)
    except Exception as error:
        report["report_errors"].append({"stage":"before_restore","error":str(error),"error_type":type(error).__name__})
    recovered=recover_raids(raids,directory)
    report["restored"]=recovered
    report["concurrency_passed"]=("error" not in report and report["exclusive_damage_isolation"] and report["simultaneous_combat"] and
        not report["report_errors"] and all(not r.cleanup_errors for r in raids) and
        all(result.get("restored") is True for result in recovered) and
        all(sum(v["boss_damage"] for v in r.metrics.values())>0 for r in raids))
    try:
        lab.write_json(directory/"report.json",report)
    except Exception as error:
        report["report_errors"].append({"stage":"after_restore","error":str(error),"error_type":type(error).__name__})
        report["concurrency_passed"]=False
        print(json.dumps(report,indent=2),file=sys.stderr)
    print(json.dumps({"concurrency_passed":report["concurrency_passed"],"exclusive_damage_isolation":report["exclusive_damage_isolation"],
        "simultaneous_combat":report["simultaneous_combat"],"report":str(directory/"report.json"),"restored":recovered,
        "cleanup_errors":{r.name:r.cleanup_errors for r in raids if r.cleanup_errors},"report_errors":report["report_errors"]},indent=2))
    if interrupted:
        raise KeyboardInterrupt
    if not report["concurrency_passed"]:
        raise RuntimeError("Concurrency acceptance conditions were not all met")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("run","restore"))
    parser.add_argument("--instances",nargs=2,default=["default","raid-b"])
    parser.add_argument("--seconds",type=int,default=45,help="observed game seconds per raid (15..60); each realm has its own speed")
    parser.add_argument("--instance")
    parser.add_argument("--output")
    parser.add_argument("--probe-owner",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.action=="restore":
        restore(args.instance,args.output,args.probe_owner)
    else:
        if not 15<=args.seconds<=60:
            parser.error("test window must be 15..60 game seconds")
        run(args.instances,args.seconds)


if __name__=="__main__":
    main()
