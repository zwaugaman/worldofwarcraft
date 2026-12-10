import json
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock, patch

import windows_lab as lab
from scenario import Scenario, controller_observation, encounter_evidence, kill_evidence, reserve_scenario_ports


class ObservationAndStagingTests(unittest.TestCase):
    def test_only_context_timeout_retries_a_read_and_records_it(self):
        scenario=Scenario.__new__(Scenario)
        scenario.lua=Mock(side_effect=[RuntimeError("wow:1: context deadline exceeded"),{"alive":True}])
        value,retry=scenario.observe_readonly("Garwin","return me.alive()")
        self.assertEqual(value,{"alive":True})
        self.assertEqual(retry["attempts"],2)
        self.assertEqual(scenario.lua.call_count,2)
        scenario.lua=Mock(side_effect=RuntimeError("invalid session"))
        with self.assertRaisesRegex(RuntimeError,"invalid session"):
            scenario.observe_readonly("Garwin","return me.alive()")
        self.assertEqual(scenario.lua.call_count,1)

    def test_repeated_read_timeout_still_fails(self):
        scenario=Scenario.__new__(Scenario)
        scenario.lua=Mock(side_effect=RuntimeError("context deadline exceeded"))
        with self.assertRaisesRegex(RuntimeError,"context deadline exceeded"):
            scenario.observe_readonly("Garwin","return me.alive()")
        self.assertEqual(scenario.lua.call_count,2)

    def stage_fixture(self,values):
        scenario=Scenario.__new__(Scenario)
        scenario.state={}
        scenario.lua=Mock(side_effect=values)
        scenario.wait=lambda predicate,*args:predicate()
        scenario.save=Mock()
        scenario.stage_move=Mock()
        return scenario

    @staticmethod
    def stage_value(x=10,ok=True,combat=False):
        return {"position":{"map":533,"x":x,"y":20,"z":30},"movement":{"state":"free"},
                "moving":False,"combat":combat,"result":{"ok":ok}}

    def test_successful_move_requires_observed_position_and_one_bounded_retry(self):
        scenario=self.stage_fixture([self.stage_value(x=0),self.stage_value()])
        scenario.finish_stage_move("Fenold",10,20,30)
        scenario.stage_move.assert_called_once_with("Fenold",10,20,30)
        self.assertEqual(scenario.state["staging_retries"][0]["position"]["x"],0)
        scenario=self.stage_fixture([self.stage_value(x=0),self.stage_value(x=0)])
        with self.assertRaisesRegex(RuntimeError,"position did not hold"):
            scenario.finish_stage_move("Fenold",10,20,30)
        self.assertEqual(scenario.stage_move.call_count,1)

    def test_failed_move_or_new_combat_does_not_retry_preparation(self):
        for value in (self.stage_value(ok=False),self.stage_value(combat=True)):
            scenario=self.stage_fixture([value])
            with self.assertRaises(RuntimeError):
                scenario.finish_stage_move("Fenold",10,20,30)
            scenario.stage_move.assert_not_called()


class ControllerEvidenceTests(unittest.TestCase):
    def test_live_probe_is_scripted_without_inventing_llm_or_native_ai(self):
        observed=controller_observation([{"id":17,"name":"concurrency_probe","state":"waiting"}],
            {"done":False,"controller":{"kind":"sdk_lua","autonomous":False}},"now")
        self.assertTrue(observed["driver"]["active"])
        self.assertEqual(observed["gameplay_owner"]["kind"],"sdk_lua")
        self.assertFalse(observed["fixture"]["autonomous"])
        self.assertEqual(observed["native_ai"]["attachment"],"unknown")
        self.assertEqual(observed["llm"]["inference_activity"],"unknown")

    def test_historical_probe_does_not_claim_a_live_controller(self):
        for state in ("done","failed","stopped"):
            with self.subTest(state=state):
                observed=controller_observation([{"id":17,"name":"concurrency_probe","state":state}],
                    {"done":False,"controller":{"kind":"sdk_lua","autonomous":False}},"now")
                self.assertFalse(observed["driver"]["active"])
                self.assertEqual(observed["gameplay_owner"]["kind"],"unknown")
                self.assertNotIn("fixture",observed)

    def test_other_live_lua_task_does_not_claim_probe_ownership(self):
        observed=controller_observation([{"id":18,"name":"inspection","state":"running"}],
            {"done":True,"controller":{"kind":"sdk_lua","autonomous":False}},"now")
        self.assertEqual(observed["driver"]["kind"],"sdk_lua")
        self.assertEqual(observed["gameplay_owner"]["kind"],"unknown")
        self.assertNotIn("fixture",observed)


class KillEvidenceTests(unittest.TestCase):
    def test_only_native_boss_kill_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory) / "Tank.events.jsonl"
            events=[{"type":"damage","data":{"victim":{"entry":15956}}},
                    {"type":"kill","data":{"victim":{"entry":16573}}},
                    {"type":"notice","data":{"message":"Anub'Rekhan disappeared"}}]
            path.write_text("\n".join(json.dumps(e) for e in events)+"\n{",encoding="utf-8")
            self.assertIsNone(kill_evidence(Path(directory)))
            events.append({"type":"party_kill","data":{"victim":{"entry":15956,"guid":"boss-guid"}}})
            path.write_text("\n".join(json.dumps(e) for e in events),encoding="utf-8")
            self.assertEqual(kill_evidence(Path(directory))["event"]["data"]["victim"]["guid"],"boss-guid")


class ConcurrentPortTests(unittest.TestCase):
    def test_independent_realms_reserve_disjoint_ports_and_reuse_their_state(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(lab,"DEFAULT_LAB",Path(directory)), \
                patch.object(lab,"port_available",return_value=True):
            barrier=Barrier(2)
            paths=[Path(directory)/"instances"/name/"scenarios/raid/state.json" for name in ("a","b")]
            def reserve(path):
                barrier.wait()
                return reserve_scenario_ports(path,{"test_marker":str(path)})
            with ThreadPoolExecutor(max_workers=2) as pool:
                states=list(pool.map(reserve,paths))
            self.assertEqual(len({p for state in states for p in (state["rpc_port"],state["viewer_port"])}),4)
            for path,state in zip(paths,states):
                self.assertEqual(reserve_scenario_ports(path,{}),state)

    def test_pull_prevents_preparation_teleports_without_claiming_a_kill(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory) / "Tank.events.jsonl"
            hit={"type":"damage","data":{"src":{"guid":"tank"},"dst":{"entry":15956},"amount":25}}
            path.write_text(json.dumps(hit),encoding="utf-8")
            self.assertEqual(encounter_evidence(Path(directory)),hit)
            self.assertIsNone(kill_evidence(Path(directory)))


if __name__=="__main__":
    unittest.main()
