"""Independent simulation clocks, partial preparation and failed cleanup/recovery."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import nullcontext, redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import tempfile
from threading import Barrier, Event, Timer
import time
import unittest
from unittest.mock import Mock, patch

import raid_concurrency as runner
import windows_lab as lab


class RaidConcurrencyTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        for name,value in (("DEFAULT_LAB",self.root),("INSTANCES",self.root/"instances")):
            change=patch.object(lab,name,value)
            change.start()
            self.addCleanup(change.stop)

    def raid(self,name="test-a",speed=.5):
        directory=lab.INSTANCES/name
        actors=[{"Char":"Tank"},{"Char":"Healer"}]
        lab.write_json(directory/"scenarios/raid/state.json",{"rpc_port":24000 if name=="test-a" else 24002,
            "viewer_port":24001 if name=="test-a" else 24003})
        lab.write_json(directory/"scenarios/raid/plan.json",{"scenario":{"Agents":actors},"roles":{"Tank":"Tank","Healer":"Healer"}})
        start=21000 if name=="test-a" else 22000
        lab.write_json(directory/"instance.json",{"ports":{key:start+i for i,key in enumerate(lab.DEFAULT_PORTS)}})
        lab.write_json(directory/"processes.json",{"world":{"pid":start},"mysql":{"pid":start+1}})
        raid=runner.Raid(name)
        raid.speed=speed
        raid.seconds=45
        raid.begin_ms=raid.start_ms=100000
        raid.boss="boss"
        raid.baseline=self.sample(raid)
        return raid

    def sample(self,raid,now=100000):
        return {"realm":raid.name,"boss":{"guid":"boss","health":1000,"max_health":1000,"in_combat":False},
            "actors":{a["Char"]:{"now_ms":now,"simulation_speed":raid.speed,"guid":a["Char"],"alive":True,
                "in_combat":False,"health":{"current":100,"max":100},"probe_owner":raid.owner,
                "probe":{"owner":raid.owner,"started_ms":100000,"done":False}} for a in raid.actors},"errors":[]}

    def test_half_and_double_speed_complete_at_their_own_game_deadlines(self):
        for speed,wall_duration in ((.5,90),(2,22.5)):
            with self.subTest(speed=speed), patch.object(runner.time,"monotonic") as monotonic:
                monotonic.return_value=10
                deadline=runner.GameDeadline(100000,45,speed,"combat")
                monotonic.return_value=10+wall_duration/2
                self.assertFalse(deadline.expired(122500))
                monotonic.return_value=10+wall_duration
                self.assertTrue(deadline.expired(145000))
                self.assertAlmostEqual(deadline.evidence()["wall_seconds"],wall_duration)

    def test_stalled_game_clock_still_hits_a_bounded_wall_watchdog(self):
        with patch.object(runner.time,"monotonic",return_value=0) as monotonic:
            deadline=runner.GameDeadline(100000,45,.5,"stalled combat")
            monotonic.return_value=deadline.wall_timeout
            with self.assertRaisesRegex(TimeoutError,"wall watchdog"):
                deadline.expired(100001)

    def test_backwards_and_malformed_game_timestamps_fail_explicitly(self):
        deadline=runner.GameDeadline(100000,45,2,"combat")
        for value in (99999,None,float("nan"),True):
            with self.subTest(value=value),self.assertRaises(RuntimeError):
                deadline.expired(value)

    def test_window_waits_for_each_actors_actual_lua_start(self):
        raid=self.raid()
        raid.window=runner.GameDeadline(100000,60,.5,"combat")
        sample=self.sample(raid,145000)
        sample["actors"]["Healer"]["probe"]["started_ms"]=105000
        self.assertFalse(raid.window_complete(sample))
        sample["actors"]["Tank"]["now_ms"]=150000
        sample["actors"]["Healer"]["now_ms"]=150000
        self.assertTrue(raid.window_complete(sample))

    def test_observation_history_is_bounded_and_truncation_is_explicit(self):
        raids=[self.raid(),self.raid("test-b",2)]
        observations=runner.ObservationLog(raids,max_samples=3)
        for sequence in range(20):
            for raid in raids:
                sample=self.sample(raid,100000+sequence)
                sample["sequence"]=sequence
                observations.record(raid,sample,sequence*.01,sequence*.01+.001,False)
        report={"simultaneous_combat":False}
        observations.apply(report)
        self.assertEqual(len(report["samples"]),3)
        self.assertEqual(report["sampling"]["dropped_batches"],37)
        self.assertEqual(report["sampling"]["observations"],{raid.name:20 for raid in raids})
        self.assertTrue(all(sample["sequence"]>=18 for group in report["samples"] for sample in group))

    def test_stale_or_slow_observations_cannot_establish_combat_overlap(self):
        raids=[self.raid(),self.raid("test-b",2)]
        samples=[self.sample(raid) for raid in raids]
        for sample in samples:
            sample["boss"].update(health=900,in_combat=True)
        for first_finished in (.1,2.0):
            with self.subTest(first_finished=first_finished):
                observations=runner.ObservationLog(raids)
                observations.record(raids[0],samples[0],0,first_finished,False)
                observations.record(raids[1],samples[1],2,2.1,False)
                report={}
                observations.apply(report)
                self.assertFalse(report["simultaneous_combat"])
                observations.record(raids[0],samples[0],2.1,2.2,False)
                observations.apply(report)
                self.assertTrue(report["simultaneous_combat"])

    def test_finished_world_is_not_paired_with_a_later_combat_observation(self):
        raids=[self.raid(),self.raid("test-b",2)]
        observations=runner.ObservationLog(raids)
        for index,raid in enumerate(raids):
            sample=self.sample(raid)
            sample["boss"].update(health=900,in_combat=True)
            observations.record(raid,sample,index*.1,index*.1+.01,index==0)
        report={}
        observations.apply(report)
        self.assertFalse(report["simultaneous_combat"])

    def test_published_progress_is_stable_while_more_observations_arrive(self):
        raids=[self.raid(),self.raid("test-b",2)]
        observations=runner.ObservationLog(raids)
        observations.record(raids[0],self.sample(raids[0]),0,.01,False)
        report={}
        observations.apply(report)
        published=json.dumps(report)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(observations.record,raids[1],self.sample(raids[1]),.01,.02,False).result()
        self.assertEqual(json.dumps(report),published)
        newer={}
        observations.apply(newer)
        self.assertEqual(newer["sampling"]["observations"][raids[1].name],1)

    def test_fast_sampling_coalesces_report_writes_and_bounds_retained_state(self):
        raids=[self.raid(),self.raid("test-b",2)]
        for raid in raids:
            raid.cleanup_needed=True
            def sample(raid=raid):
                value=self.sample(raid)
                value["sequence"]=raid.snapshot.call_count
                return value
            raid.snapshot=Mock(side_effect=sample)
            raid.window_complete=Mock(side_effect=lambda sample:sample["sequence"]>=1000)
            raid.pause=Mock()
            raid.finish=Mock()
        report={"realms":{r.name:{} for r in raids},"samples":[],"simultaneous_combat":False}
        published=[]
        def publish(*args):
            published.append(time.monotonic())
        with ThreadPoolExecutor(max_workers=2) as pool,patch.object(lab,"write_json",side_effect=publish):
            runner.observe_raids(raids,report,self.root,pool,{})
        self.assertEqual(report["sampling"]["observations"],{r.name:1000 for r in raids})
        self.assertEqual(len(report["samples"]),256)
        self.assertEqual(report["sampling"]["dropped_batches"],2000-256)
        self.assertTrue(published)
        self.assertTrue(all(b-a>=1.0 for a,b in zip(published[:-2],published[1:-1])),published)
        self.assertTrue(all(r.done and not r.cleanup_errors for r in raids))

    def test_early_lua_completion_preserves_a_wipe_without_waiting_for_wall_time(self):
        raid=self.raid(speed=2)
        raid.window=runner.GameDeadline(100000,60,2,"combat")
        sample=self.sample(raid,110000)
        for actor in sample["actors"].values():
            actor["alive"]=False
            actor["probe"]["done"]=True
        self.assertTrue(raid.window_complete(sample))

    def test_partial_prepare_is_cleaned_even_before_arming(self):
        raid=self.raid()
        def interrupted(name,code):
            if name=="Healer":
                raise RuntimeError("acknowledgement lost after positioning")
            return True
        with patch.object(raid,"snapshot",return_value=raid.baseline),patch.object(raid,"lua",side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError,"acknowledgement lost"):
                raid.prepare(45)
        self.assertTrue(raid.cleanup_needed)
        self.assertFalse(raid.armed)
        raid.finish=Mock()
        report={"realms":{raid.name:{}}}
        runner.cleanup_raids([raid],report)
        raid.finish.assert_called_once()
        self.assertTrue(report["realms"][raid.name]["cleanup_attempted"])

    def test_preparation_uses_observed_game_time_for_slow_and_fast_realms(self):
        for speed in (.5,2):
            with self.subTest(speed=speed):
                raid=self.raid(speed=speed)
                wall=[0.0]
                def lua(name,code):
                    if "return {now_ms=now(),position=" in code:
                        return {"now_ms":100000+wall[0]*speed*1000,
                                "position":{"ok":True} if wall[0]*speed>=15 else None}
                    return True
                with patch.object(raid,"snapshot",return_value=raid.baseline),patch.object(raid,"lua",side_effect=lua), \
                     patch.object(runner.time,"monotonic",side_effect=lambda:wall[0]), \
                     patch.object(runner.time,"sleep",side_effect=lambda seconds:wall.__setitem__(0,wall[0]+seconds)):
                    raid.prepare(45)
                self.assertTrue(raid.armed)
                self.assertAlmostEqual(raid.timing["preposition"]["wall_seconds"],15/speed,delta=.25)

    def test_snapshot_failure_does_not_prevent_owned_task_cleanup_or_metrics(self):
        raid=self.raid()
        raid.last_snapshot=raid.baseline
        def lua(name,code):
            return [] if "combat.log" in code else {"owned":True}
        with patch.object(raid,"snapshot",side_effect=RuntimeError("snapshot unavailable")), \
             patch.object(raid,"lua",side_effect=lua),patch.object(raid,"soap") as soap:
            raid.finish()
        self.assertTrue(raid.done)
        self.assertEqual(len(raid.metrics),2)
        self.assertEqual(soap.call_count,2)
        self.assertEqual(raid.cleanup_errors[0]["stage"],"snapshot")
        self.assertEqual(raid.end["actors"],raid.baseline["actors"])
        self.assertTrue(raid.end["snapshot_unconfirmed"])
        self.assertFalse(raid.metrics["Tank"]["endpoint_verified"])

    def test_script_metrics_and_teleport_failures_preserve_other_actors_evidence(self):
        raid=self.raid()
        endpoint=self.sample(raid,120000)
        endpoint["boss"]["health"]=900
        entries=[{"t":110000,"kind":"melee","amount":100,"src":{"guid":"Tank"},"dst":{"guid":"boss"}}]
        def lua(name,code):
            if "combat.log" in code:
                if name=="Healer":
                    raise RuntimeError("metric failure")
                return entries
            if name=="Tank":
                raise RuntimeError("stop script failure")
            return {"owned":True}
        with patch.object(raid,"lua",side_effect=lua),patch.object(raid,"soap",side_effect=RuntimeError("teleport failure")) as soap:
            raid.finish(endpoint)
        self.assertTrue(raid.done)
        self.assertEqual(raid.metrics["Tank"]["boss_damage"],100)
        self.assertEqual(raid.metrics["Tank"]["combat_log"],entries)
        self.assertEqual({error["stage"] for error in raid.cleanup_errors},{"stop_tasks","metrics","teleport"})
        self.assertEqual(raid.end["boss"]["health"],900)
        soap.assert_called_once_with("teleport name Healer Stormwind")

    def test_metrics_exclude_old_probe_damage_and_hits_after_the_measured_window(self):
        for previous in (True,False):
            with self.subTest(previous_probe=previous):
                raid=self.raid()
                endpoint=self.sample(raid,120000)
                for actor in endpoint["actors"].values():
                    actor["probe"].update(owner="previous-run" if previous else raid.owner,
                        started_ms=1 if previous else 100000,ended_ms=115000)
                entries=[{"t":timestamp,"kind":"melee","amount":amount,"src":{"guid":"Tank"},"dst":{"guid":"boss"}}
                         for timestamp,amount in ((50000,999),(110000,7),(117000,20),(130000,500))]
                with patch.object(raid,"lua",side_effect=lambda n,c:entries if "combat.log" in c else {"owned":True}),patch.object(raid,"soap"):
                    raid.finish(endpoint)
                metric=raid.metrics["Tank"]
                self.assertEqual(metric["boss_damage"],27 if previous else 7)
                self.assertEqual(metric["measured_start_ms"],100000)
                self.assertEqual(metric["measured_end_ms"],120000 if previous else 115000)
                self.assertEqual(metric["combat_log"],entries)

    def test_unowned_actor_is_not_teleported(self):
        raid=self.raid()
        raid.armed=True
        with patch.object(raid,"lua",side_effect=lambda name,code: [] if "combat.log" in code else {"owned":False}), \
             patch.object(raid,"soap") as soap:
            raid.finish(self.sample(raid))
        soap.assert_not_called()
        self.assertTrue(all(error["error_type"]=="OwnershipError" for error in raid.cleanup_errors))
        self.assertEqual(len(raid.cleanup_errors),2)

    def test_automatic_restore_validates_all_actors_before_reviving_or_stopping(self):
        raid=self.raid()
        scenario=Mock()
        scenario.names=["Tank","Healer"]
        scenario.lua.side_effect=[True,RuntimeError("another controller has an active task")]
        with patch("scenario.Scenario",return_value=scenario),patch.object(lab,"select_instance"), \
             patch.object(lab,"file_lock",return_value=nullcontext()),patch.object(lab,"soap") as soap:
            with self.assertRaisesRegex(RuntimeError,"another controller"):
                runner.restore(raid.name,self.root/"result.json",probe_owner=raid.owner)
        self.assertEqual(scenario.lua.call_count,2)
        scenario.stop.assert_not_called()
        soap.assert_not_called()

    def test_failed_finish_does_not_mask_original_failure_or_other_world_cleanup(self):
        raids=[self.raid(),self.raid("test-b",2)]
        for raid in raids:
            raid.cleanup_needed=True
        raids[0].finish=Mock(side_effect=RuntimeError("finish failed"))
        raids[1].finish=Mock()
        report={"error":"original pull failure","realms":{r.name:{} for r in raids}}
        runner.cleanup_raids(raids,report)
        raids[1].finish.assert_called_once()
        self.assertEqual(report["error"],"original pull failure")
        self.assertEqual(report["realms"][raids[0].name]["cleanup_errors"][0]["stage"],"finish")

    def test_failure_cleanup_starts_both_worlds_before_either_finishes(self):
        raids=[self.raid(),self.raid("test-b",2)]
        entered=Event()
        released=Event()
        overlapped=[]
        def slow():
            entered.set()
            overlapped.append(released.wait(timeout=2))
        def fast():
            self.assertTrue(entered.wait(timeout=2))
            released.set()
        for raid,finish in zip(raids,(slow,fast)):
            raid.cleanup_needed=True
            raid.finish=Mock(side_effect=finish)
        report={"realms":{r.name:{} for r in raids}}
        runner.cleanup_raids(raids,report)
        self.assertEqual(overlapped,[True])
        self.assertTrue(all(raid.done for raid in raids))
        self.assertTrue(all(not raid.cleanup_errors for raid in raids))

    def test_cancelled_cleanup_job_does_not_skip_the_other_world_or_retry_unknown_work(self):
        raids=[self.raid(),self.raid("test-b",2)]
        for raid in raids:
            raid.cleanup_needed=True
            raid.finish=Mock()
        cancelled=Future()
        cancelled.cancel()
        report={"error":"original failure","realms":{r.name:{} for r in raids}}
        runner.cleanup_raids(raids,report,{raids[0].name:cancelled})
        raids[0].finish.assert_not_called()
        raids[1].finish.assert_called_once()
        self.assertEqual(report["error"],"original failure")
        self.assertEqual(raids[0].cleanup_errors[0]["error_type"],"CancelledError")

    def test_worker_interrupt_is_recorded_while_other_cleanup_completes(self):
        raids=[self.raid(),self.raid("test-b",2)]
        for raid in raids:
            raid.cleanup_needed=True
            raid.finish=Mock()
        raids[0].finish.side_effect=KeyboardInterrupt
        report={"realms":{r.name:{} for r in raids}}
        runner.cleanup_raids(raids,report)
        self.assertTrue(all(raid.done for raid in raids))
        raids[1].finish.assert_called_once()
        self.assertEqual(raids[0].cleanup_errors[0]["error_type"],"KeyboardInterrupt")

    def test_slow_cleanup_does_not_delay_observing_and_stopping_the_other_world(self):
        self.observe_with_blocked_cleanup()

    def test_controller_failure_still_stops_the_other_world_while_cleanup_is_blocked(self):
        self.observe_with_blocked_cleanup(controller_failure=True)

    def test_report_write_failure_still_cleans_both_worlds_without_waiting_for_first(self):
        self.observe_with_blocked_cleanup(publish_failure=True)

    def test_cancelled_observer_cleanup_finishes_without_spinning_or_duplicating_errors(self):
        raids=[self.raid(),self.raid("test-b",2)]
        for raid in raids:
            raid.cleanup_needed=True
            raid.snapshot=Mock(return_value=self.sample(raid,145000))
            raid.window_complete=Mock(return_value=True)
            raid.finish=Mock()
        cancelled=Future()
        cancelled.cancel()
        report={"realms":{r.name:{} for r in raids},"samples":[],"simultaneous_combat":False}
        pending={}
        guardian=Timer(2,lambda:setattr(raids[0],"done",True))
        guardian.start()
        with ThreadPoolExecutor(max_workers=2) as pool,patch.object(lab,"write_json"):
            submit=Mock(side_effect=lambda fn,raid,sample:cancelled if raid is raids[0] else pool.submit(fn,raid,sample))
            try:
                runner.observe_raids(raids,report,self.root,Mock(submit=submit),pending)
                self.assertEqual(raids[0].cleanup_errors[0]["error_type"],"CancelledError")
            finally:
                guardian.cancel()
                guardian.join()
                runner.cleanup_raids(raids,report,pending)
        self.assertEqual(len(raids[0].cleanup_errors),1)
        raids[0].finish.assert_not_called()
        raids[1].finish.assert_called_once()

    def observe_with_blocked_cleanup(self,controller_failure=False,publish_failure=False):
        raids=[self.raid(),self.raid("test-b",2)]
        entered=Event()
        released=Event()
        overlapped=[]
        events=[]
        for raid in raids:
            raid.cleanup_needed=True
        def slow(sample):
            events.append("first cleanup")
            entered.set()
            overlapped.append(released.wait(timeout=2))
            raids[0].end=sample
            raids[0].metrics={"Tank":{"boss_damage":9}}
        def fast(sample=None):
            self.assertTrue(entered.wait(timeout=2))
            events.append("second cleanup")
            released.set()
            raids[1].end=sample
        def snapshot():
            if raids[1].snapshot.call_count==1:
                self.assertFalse(raids[1].finish.called,"A realm must be observed before its own cleanup")
            else:
                self.assertTrue(entered.wait(timeout=2))
                events.append("second observed during cleanup")
                if controller_failure:
                    raise RuntimeError("original controller failure")
            return self.sample(raids[1],145000)
        raids[0].snapshot=Mock(return_value=self.sample(raids[0],145000))
        raids[0].window_complete=Mock(return_value=True)
        raids[0].finish=Mock(side_effect=slow)
        raids[1].snapshot=Mock(side_effect=snapshot)
        raids[1].window_complete=Mock(side_effect=[False,True])
        raids[1].finish=Mock(side_effect=fast)
        report={"realms":{r.name:{} for r in raids},"samples":[],"simultaneous_combat":False}
        pending={}
        def publish(*args):
            if publish_failure:
                self.assertTrue(entered.wait(timeout=2))
                raise PermissionError("original report write failure")
        with ThreadPoolExecutor(max_workers=2) as pool,patch.object(lab,"write_json",side_effect=publish), \
             patch.object(runner.time,"sleep"):
            try:
                if controller_failure or publish_failure:
                    with self.assertRaisesRegex(PermissionError if publish_failure else RuntimeError,
                                               "original report write failure" if publish_failure else "original controller failure"):
                        runner.observe_raids(raids,report,self.root,pool,pending)
                else:
                    runner.observe_raids(raids,report,self.root,pool,pending)
            finally:
                runner.cleanup_raids(raids,report,pending)
                released.set()
        self.assertEqual(overlapped,[True])
        raids[0].snapshot.assert_called_once()
        raids[0].finish.assert_called_once()
        raids[1].finish.assert_called_once()
        if not publish_failure:
            self.assertLess(events.index("second observed during cleanup"),events.index("second cleanup"))
        self.assertEqual(report["realms"][raids[0].name]["metrics"]["Tank"]["boss_damage"],9)
        self.assertFalse(any(r.cleanup_errors for r in raids))

    def test_run_restores_both_worlds_after_prepare_finish_and_restore_failures(self):
        self.run_failure()

    def test_full_runner_measures_each_speed_in_game_time(self):
        raids=[self.raid(),self.raid("test-b",2)]
        clocks={raid.name:100000 for raid in raids}
        for raid in raids:
            def prepare(seconds,raid=raid):
                raid.seconds=seconds
                raid.cleanup_needed=raid.armed=True
                return raid.baseline
            def sample(allow_partial=False,raid=raid):
                if raid.probe_start is not None:
                    clocks[raid.name]+=500*raid.speed
                value=self.sample(raid,clocks[raid.name])
                if raid.probe_start is not None:
                    elapsed=value["actors"]["Tank"]["now_ms"]-raid.start_ms
                    if elapsed>=16000:
                        value["boss"].update(health=900,in_combat=True)
                    for actor in value["actors"].values():
                        actor["probe"]={"owner":raid.owner,"started_ms":raid.start_ms,"done":elapsed>=raid.seconds*1000}
                        actor["in_combat"]=elapsed<raid.seconds*1000
                return value
            def lua(name,code,raid=raid):
                if "combat.log" in code:
                    return [{"t":raid.start_ms+16000,"kind":"melee","amount":100,"src":{"guid":name},"dst":{"guid":"boss"}}]
                if "concurrency_probe_config.go=true" in code:
                    return {"now_ms":clocks[raid.name]}
                return {"owned":True}
            raid.prepare=Mock(side_effect=prepare)
            raid.snapshot=Mock(side_effect=sample)
            raid.lua=Mock(side_effect=lua)
            raid.soap=Mock()
            raid.pause=Mock(side_effect=lambda:time.sleep(.001))
        write=lab.write_json
        with patch.object(runner,"Raid",side_effect=raids), \
             patch.object(lab,"write_json",side_effect=lambda p,v:write(p,v) if "concurrency_passed" in v else None), \
             patch.object(lab,"file_lock",side_effect=lambda *a,**k:nullcontext()), \
             patch.object(runner,"recover_raid",side_effect=lambda r,d:{"instance":r.name,"restored":True}), \
             redirect_stdout(io.StringIO()):
            runner.run([r.name for r in raids],45)
        report=lab.read_json(next((self.root/"concurrency").glob("*/report.json")))
        self.assertTrue(report["concurrency_passed"])
        self.assertTrue(report["simultaneous_combat"])
        for raid in raids:
            elapsed=report["realms"][raid.name]["timing"]["combat"]
            self.assertAlmostEqual(elapsed["game_seconds"],45,delta=.5)
            self.assertAlmostEqual(elapsed["game_seconds"]/raid.speed,45/raid.speed,delta=.25)
            self.assertEqual(report["realms"][raid.name]["metrics"]["Tank"]["boss_damage"],100)
        self.assertGreaterEqual(report["realms"]["test-a"]["timing"]["first_damage"]["game_seconds"],16)

    def test_report_write_failure_does_not_skip_independent_restores(self):
        report=self.run_failure(disk_failure=True)
        self.assertEqual(report["report_errors"][0]["stage"],"before_restore")

    def test_keyboard_interrupt_still_cleans_and_restores_both_worlds(self):
        report=self.run_failure(interrupt=True)
        self.assertEqual(report["error_type"],"KeyboardInterrupt")

    def run_failure(self,disk_failure=False,interrupt=False):
        raids=[self.raid(),self.raid("test-b",2)]
        preparing=Barrier(2)
        def prepare(raid,fail):
            raid.cleanup_needed=True
            preparing.wait(timeout=2)
            if fail:
                if interrupt:
                    raise KeyboardInterrupt
                raise RuntimeError("original prepare failure")
            raid.armed=True
            return raid.baseline
        raids[0].prepare=Mock(side_effect=lambda seconds:prepare(raids[0],True))
        raids[1].prepare=Mock(side_effect=lambda seconds:prepare(raids[1],False))
        raids[0].finish=Mock(side_effect=RuntimeError("cleanup RPC failure"))
        def finish():
            raids[1].done=True
            raids[1].end=raids[1].baseline
            raids[1].metrics={"Tank":{"boss_damage":12,"combat_log":[{"amount":12}]}}
        raids[1].finish=Mock(side_effect=finish)
        recovered=[]
        def recover(raid,directory):
            recovered.append(raid.name)
            if raid.name=="test-a":
                raise RuntimeError("first restore failed")
            return {"instance":raid.name,"restored":True}
        write=lab.write_json
        attempts=[]
        def publish(path,value):
            attempts.append(path)
            if disk_failure and len(attempts)==2:
                raise PermissionError("report file is shared")
            return write(path,value)
        with patch.object(runner,"Raid",side_effect=raids),patch.object(lab,"file_lock",side_effect=lambda *a,**k:nullcontext()), \
             patch.object(runner,"recover_raid",side_effect=recover),patch.object(lab,"write_json",side_effect=publish), \
             redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt if interrupt else RuntimeError):
                runner.run([r.name for r in raids],45)
        self.assertEqual(set(recovered),{r.name for r in raids})
        raids[0].finish.assert_called_once()
        raids[1].finish.assert_called_once()
        paths=list((self.root/"concurrency").glob("*/report.json"))
        self.assertEqual(len(paths),1)
        report=lab.read_json(paths[0])
        self.assertFalse(report["concurrency_passed"])
        if not interrupt:
            self.assertEqual(report["error"],"original prepare failure")
        self.assertEqual(report["realms"]["test-b"]["metrics"]["Tank"]["boss_damage"],12)
        self.assertEqual([r["restored"] for r in report["restored"]],[False,True])
        self.assertEqual(report["realms"]["test-a"]["cleanup_errors"][0]["error"],"cleanup RPC failure")
        return report


if __name__=="__main__":
    unittest.main()
