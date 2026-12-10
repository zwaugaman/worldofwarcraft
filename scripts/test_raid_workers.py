"""Scoped actor workers: bounded reuse, nested calls, deadlines and drained errors."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from pathlib import Path
import json
import subprocess
import sys
from threading import Barrier, Event, Lock, current_thread
import time
import unittest
from unittest.mock import patch

import raid_concurrency as runner
import test_raid_concurrency as fixtures
import test_windows_deadlines as deadlines
import windows_lab as lab


class RaidWorkerTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.RaidConcurrencyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.raid=self.fixture.raid()

    def test_many_batches_reuse_ten_workers_and_join_all_of_them(self):
        self.raid.actors=[{"Char":f"Actor{i:02d}"} for i in range(10)]
        barrier=Barrier(10)
        seen=set()
        lock=Lock()
        def actor(value):
            barrier.wait(timeout=3)
            with lock:
                seen.add(current_thread())
            return value["Char"]
        with self.raid.actor_workers():
            for index in range(25):
                if index%2:
                    result=self.raid.each(actor)
                else:
                    result,errors=self.raid.collect(actor,"reuse")
                    self.assertFalse(errors)
                self.assertEqual(len(result),10)
            self.assertEqual(len(seen),10)
            self.assertTrue(all(thread.is_alive() for thread in seen))
        self.assertFalse(any(thread.is_alive() for thread in seen))

    def test_nested_scopes_keep_workers_alive_until_the_outer_scope_exits(self):
        barrier=Barrier(2)
        def actor(value):
            barrier.wait(timeout=2)
            return current_thread()
        with self.raid.actor_workers():
            first=set(self.raid.each(actor).values())
            with self.raid.actor_workers():
                second=set(self.raid.each(actor).values())
            third=set(self.raid.each(actor).values())
            self.assertEqual(first,second)
            self.assertEqual(first,third)
            self.assertTrue(all(thread.is_alive() for thread in first))
        self.assertFalse(any(thread.is_alive() for thread in first))

    def test_standalone_calls_leave_no_idle_workers_behind(self):
        threads=set(self.raid.each(lambda actor:current_thread()).values())
        self.assertTrue(threads)
        self.assertFalse(any(thread.is_alive() for thread in threads))

    def test_failed_batch_drains_running_callbacks_before_returning_and_pool_remains_usable(self):
        barrier=Barrier(2)
        entered,released,completed,returned=Event(),Event(),Event(),Event()
        def actor(value):
            barrier.wait(timeout=2)
            if value["Char"]=="Tank":
                raise ValueError("actor failed")
            entered.set()
            released.wait(timeout=2)
            completed.set()
            return value["Char"]
        def invoke():
            try:
                self.raid.each(actor)
            finally:
                returned.set()
        with self.raid.actor_workers(),ThreadPoolExecutor(max_workers=1) as caller:
            future=caller.submit(invoke)
            try:
                self.assertTrue(entered.wait(timeout=2))
                self.assertFalse(returned.wait(timeout=.05),"Failed batch returned with actor work still running")
            finally:
                released.set()
            with self.assertRaisesRegex(ValueError,"actor failed"):
                future.result(timeout=2)
            self.assertTrue(completed.is_set())
            self.assertEqual(self.raid.each(lambda a:a["Char"]),{"Tank":"Tank","Healer":"Healer"})

    def test_partial_submission_failure_drains_work_and_preserves_the_next_batch(self):
        entered,completed=Event(),Event()
        def actor(value):
            entered.set()
            time.sleep(.02)
            completed.set()
        with self.raid.actor_workers():
            submit=self.raid._actor_pool.submit
            count=[0]
            def failing(*args,**kwargs):
                count[0]+=1
                if count[0]==2:
                    self.assertTrue(entered.wait(timeout=2))
                    raise RuntimeError("submission failed")
                return submit(*args,**kwargs)
            with patch.object(self.raid._actor_pool,"submit",side_effect=failing):
                with self.assertRaisesRegex(RuntimeError,"submission failed"):
                    self.raid.each(actor)
            self.assertTrue(completed.is_set())
            self.assertEqual(len(self.raid.each(lambda a:a["Char"])),2)

    def test_worker_interrupt_drains_callbacks_and_does_not_poison_the_pool(self):
        barrier=Barrier(2)
        completed=Event()
        seen=set()
        def actor(value):
            seen.add(current_thread())
            barrier.wait(timeout=2)
            if value["Char"]=="Tank":
                raise KeyboardInterrupt
            time.sleep(.02)
            completed.set()
        with self.raid.actor_workers():
            with self.assertRaises(KeyboardInterrupt):
                self.raid.collect(actor,"interrupt")
            self.assertTrue(completed.is_set())
            self.assertEqual(len(self.raid.each(lambda a:a["Char"])),2)
        self.assertFalse(any(thread.is_alive() for thread in seen))

    def test_caller_deadline_bounds_real_http_work_and_does_not_leak_to_reused_workers(self):
        with deadlines.slow_server("headers") as port,self.raid.actor_workers():
            started=time.monotonic()
            with lab.deadline_scope(started+.06):
                with self.assertRaises(TimeoutError):
                    self.raid.each(lambda a:lab.local_http("GET",port,"/",timeout=2))
            self.assertLess(time.monotonic()-started,1)
            self.assertEqual(self.raid.each(lambda a:lab.time_budget(1)),{"Tank":1,"Healer":1})

    def test_nested_callbacks_inherit_context_without_leaking_changes_between_actors(self):
        trace=ContextVar("actor_trace",default="missing")
        token=trace.set("caller")
        def inner(actor):
            inherited=trace.get()
            trace.set(actor["Char"])
            return inherited
        def outer(actor):
            values=self.raid.each(inner)
            return {"values":values,"after_nested":trace.get()}
        try:
            with self.raid.actor_workers():
                results=self.raid.each(outer)
                for result in results.values():
                    self.assertEqual(result,{"values":{"Tank":"caller","Healer":"caller"},"after_nested":"caller"})
                self.assertEqual(trace.get(),"caller")
        finally:
            trace.reset(token)

    def test_nested_cross_realm_queries_complete_without_starving_actor_workers(self):
        self.fixture.raid("test-b",2)
        code='''import json,sys
from pathlib import Path
from threading import Barrier,current_thread
sys.path.insert(0,sys.argv[1])
import windows_lab as lab
from raid_concurrency import Raid
lab.DEFAULT_LAB=Path(sys.argv[2]); lab.INSTANCES=lab.DEFAULT_LAB/'instances'
first,second=Raid('test-a'),Raid('test-b')
barrier=Barrier(2); seen=set()
def leaf(actor):
    seen.add(current_thread())
    return actor['Char']
def outer(actor):
    barrier.wait(timeout=2)
    values,errors=second.collect(lambda a:first.each(leaf),'nested')
    assert not errors and len(values)==2
    return values
with first.actor_workers(),second.actor_workers():
    values=first.each(outer)
assert len(values)==2 and len(seen)==2
assert not any(thread.is_alive() for thread in seen)
print(json.dumps({'success':True,'workers':len(seen)}))
'''
        result=subprocess.run([sys.executable,"-X","utf8","-c",code,str(Path(__file__).resolve().parent),str(self.fixture.root)],
            capture_output=True,text=True,encoding="utf-8",timeout=5,**lab.hidden_process_options())
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),{"success":True,"workers":2})


if __name__=="__main__":
    unittest.main()
