"""Pacing evidence preserves legacy unknowns and separates failure from cleanup."""
import json
from pathlib import Path
import tempfile
import unittest

from raid_pacing import preparation_pacing


class PacingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value), encoding="utf-8")

    def test_legacy_successful_cleanup_does_not_prove_successful_preparation(self):
        self.write("rest-cleanup.json", {"phase": "rest", "errors": [],
                   "timing": {"wall_seconds": 40, "game_seconds": 400, "speed": 10}})
        row = preparation_pacing(self.root)["phases"][0]
        self.assertIsNone(row["outcome"])
        self.assertIsNone(row["rpc_calls"])
        self.assertIsNone(row["lua_request_code_bytes"])
        self.assertIsNone(row["cleanup_wall_seconds"])
        self.assertIsNone(row["last_observed_done_actor"])
        self.assertEqual(row["phase_game_seconds"], 400)
        self.assertEqual(row["phase_wall_seconds"], 40)

    def test_failed_action_can_have_acknowledged_cleanup_and_observed_task_progress(self):
        self.write("buffs-cleanup.json", {"phase": "buffs", "outcome": "failed", "errors": [],
            "phase_failure": {"error_type": "TimeoutError", "error": "lost reply"},
            "scheduling": {"rpc_calls": {"start": 2, "sample": 6, "stop": 2},
                "lua_request_code_bytes": {"start": 200, "sample": 60, "stop": 100},
                "actor_start_game_ms": {"Tank": 1000, "Healer": 1000},
                "task_done_observed_game_ms": {"Tank": 2000, "Healer": 9000},
                "cleanup_wall_seconds": 1, "total_wall_seconds": 5}})
        row = preparation_pacing(self.root)["phases"][0]
        self.assertEqual(row["outcome"], "failed")
        self.assertEqual(row["cleanup_errors"], [])
        self.assertEqual(row["phase_failure"]["error_type"], "TimeoutError")
        self.assertEqual(row["last_observed_done_actor"], "Healer")
        self.assertEqual(row["last_observed_done_after_game_seconds"], 8)
        self.assertEqual(sum(row["rpc_calls"].values()), 10)
        self.assertEqual(sum(row["lua_request_code_bytes"].values()), 360)

    def test_partial_or_invalid_code_byte_counts_stay_unknown(self):
        for value in ({"start": 100}, {"start": True, "sample": 1, "stop": 1},
                      {"start": -1, "sample": 1, "stop": 1}, {"start": 1.5, "sample": 1, "stop": 1}):
            with self.subTest(measurement=value):
                self.write("bytes-cleanup.json", {"phase": "rest", "scheduling": {"lua_request_code_bytes": value}})
                self.assertIsNone(preparation_pacing(self.root)["phases"][0]["lua_request_code_bytes"])

    def test_malformed_receipt_does_not_hide_other_receipts(self):
        (self.root / "broken-cleanup.json").write_text("{", encoding="utf-8")
        self.write("good-cleanup.json", {"phase": "rest", "outcome": "completed"})
        result = preparation_pacing(self.root)
        self.assertEqual(len(result["phases"]), 1)
        self.assertEqual(len(result["read_errors"]), 1)

    def test_nonfinite_negative_and_boolean_measurements_stay_unknown(self):
        self.write("bad-cleanup.json", {"phase": "bad", "timing": {
            "wall_seconds": float("nan"), "game_seconds": True}, "scheduling": {
            "total_wall_seconds": -1, "rpc_calls": {"start": True, "sample": 2, "stop": 1}}})
        row = preparation_pacing(self.root)["phases"][0]
        for key in ("phase_wall_seconds", "phase_game_seconds", "total_wall_seconds", "rpc_calls"):
            self.assertIsNone(row[key])


if __name__ == "__main__":
    unittest.main()
