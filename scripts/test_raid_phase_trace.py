from collections import Counter
import json
from pathlib import Path
import tempfile
from threading import Lock
import unittest
from unittest.mock import patch

from raid_phase_trace import PhaseTrace
from raid_tactics import prepare_phase
from test_raid_preparation_scheduling import offline_raid, operation, reply


class GoParityTraceTests(unittest.TestCase):
    def test_production_python_matches_shared_go_profiles(self):
        path = Path(__file__).resolve().parents[1] / "internal/raidphase/testdata/parity.json"
        for profile in json.loads(path.read_text()):
            with self.subTest(profile=profile["name"]):
                raid = offline_raid(profile["actors"])
                counts, lock = Counter(), Lock()

                def lua(name, code):
                    action, owner = operation(code)
                    with lock:
                        counts[action, name] += 1
                        count = counts[action, name]
                    if name == "Actor00" and action == profile["fault"]:
                        raise TimeoutError(action + " response lost")
                    done = name != raid.actors[-1]["Char"] or count >= profile["slow_after"]
                    value = reply(raid, name, action, owner, done=done, now_ms=count * 1000)
                    if name == "Actor00" and action == "sample" and count > 1:
                        if profile["fault"] == "owner":
                            value["owned"] = False
                        if profile["fault"] == "completion":
                            value["state"]["done"] = False
                    return value

                raid.lua = lua
                with tempfile.TemporaryDirectory() as root, patch("raid_tactics.time.sleep"):
                    try:
                        prepare_phase(raid, {actor["Char"]: {} for actor in raid.actors},
                                      Path(root), "parity", game_seconds=profile["budget_s"])
                    except (RuntimeError, TimeoutError):
                        self.assertEqual(profile["expected"]["outcome"], "failed")
                    receipt = json.loads((Path(root) / "parity-cleanup.json").read_text())
                self.assertEqual(receipt["outcome"], profile["expected"]["outcome"])
                expected = {key: profile["expected"][key] for key in ("start", "sample", "stop")}
                self.assertEqual(receipt["scheduling"]["rpc_calls"], expected)
                trace = receipt["replay"]
                self.assertTrue(trace["complete"])
                self.assertEqual(trace["omitted_frames"], 0)
                self.assertEqual(len(trace["frames"]), sum(expected.values()), "validation failure duplicated an RPC frame")
                self.assertEqual(trace["expected"]["outcome"], receipt["outcome"])

    def test_projection_omits_strategy_and_copies_control_fields(self):
        trace = PhaseTrace("owner", "rest", 10, ["A"])
        response = {"owned": True, "state": {"owner": "owner", "done": False, "inventory": ["large"]},
                    "tasks": [{"id": 1, "state": "running", "trace": ["large"]}], "now_ms": 1000}
        trace.begin("A")
        trace.record("A", "sample", response=response)
        response["state"]["done"] = True
        frame = trace.data["frames"][0]["response"]
        self.assertEqual(frame["state"], {"owner": "owner", "done": False})
        self.assertEqual(frame["tasks"], [{"id": 1, "state": "running"}])

    def test_trace_capacity_never_changes_phase_outcome(self):
        trace = PhaseTrace("owner", "rest", 10, ["A"], limit=1)
        for _ in range(3):
            trace.begin("A")
            trace.record("A", "sample", response={"owned": True})
        value = trace.finish("completed", {"start": 1, "sample": 3, "stop": 1})
        self.assertTrue(value["complete"])
        self.assertEqual(value["omitted_frames"], 2)
        self.assertEqual(value["expected"]["outcome"], "completed")

    def test_nonfinite_or_unsupported_observation_is_explicitly_unreplayable(self):
        for bad in (float("nan"), object()):
            trace = PhaseTrace("owner", "rest", 10, ["A"])
            trace.begin("A")
            trace.record("A", "sample", response={"now_ms": bad})
            self.assertTrue(trace.data["unreplayable"])
            json.dumps(trace.data, allow_nan=False)

    def test_raw_reply_and_local_validation_failure_remain_one_frame(self):
        for bad_stage in ("start", "stop"):
            with self.subTest(stage=bad_stage):
                raid = offline_raid(1)

                def lua(name, code):
                    action, owner = operation(code)
                    value = reply(raid, name, action, owner)
                    if bad_stage == "start" and action == "start":
                        value["task_id"] = True
                    if bad_stage == "stop" and action == "stop":
                        value["stopped"] = False
                    return value

                raid.lua = lua
                with tempfile.TemporaryDirectory() as root:
                    with self.assertRaises(RuntimeError):
                        prepare_phase(raid, {"Actor00": {}}, Path(root), "invalid")
                    receipt = json.loads((Path(root) / "invalid-cleanup.json").read_text())
                self.assertEqual(len(receipt["replay"]["frames"]), sum(receipt["scheduling"]["rpc_calls"].values()))
                selected = [frame for frame in receipt["replay"]["frames"] if frame["operation"] == bad_stage]
                self.assertEqual(len(selected), 1)
                self.assertIn("response", selected[0])
                self.assertNotIn("error", selected[0])


if __name__ == "__main__":
    unittest.main()
