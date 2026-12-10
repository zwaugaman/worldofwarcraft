"""Failure-path checks for stopping raid preparation without live actors."""

import json
from contextlib import nullcontext
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import Mock, patch

from raid_tactics import prepare_phase


def operation(code):
    match = re.search(r'return control\.(start|sample|stop)\("([a-z0-9]+)"', code)
    return match.groups()


class PreparationCleanupTests(unittest.TestCase):
    def raid(self, *, failed=False, stop_error=None):
        raid = Mock()
        raid.actors = [{"Char": "Tank"}, {"Char": "Healer"}]
        raid.speed, raid.game_ms, raid.phase_done = 1.0, 0, True
        raid.actor_workers.side_effect = nullcontext
        raid.each.side_effect = lambda fn: {a["Char"]: fn(a) for a in raid.actors}
        stops = []

        def lua(name, code):
            action, owner = operation(code)
            task_id = 11 if name == "Tank" else 22
            if action == "stop":
                stops.append(name)
                if name == "Tank" and stop_error is not None:
                    raise stop_error
                return {"owner": owner, "stopped": True, "task_ids": [task_id]}
            if action == "sample":
                return {"owned": True, "state": {"done": raid.phase_done, "owner": owner,
                            **({"error": "buff_refused"} if failed else {})},
                        "tasks": [], "now_ms": raid.game_ms, "simulation_speed": raid.speed}
            return {"task_id": task_id, "started_ms": 0, "simulation_speed": raid.speed}

        raid.lua.side_effect = lua
        return raid, stops

    def test_first_stop_failure_still_attempts_later_actors(self):
        raid, stops = self.raid(stop_error=TimeoutError("Tank stop timed out"))
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(RuntimeError):
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])
            evidence = json.loads((Path(root) / "buffs-cleanup.json").read_text())
            self.assertEqual(evidence["attempted"], ["Tank", "Healer"])
            self.assertEqual(evidence["errors"][0]["character"], "Tank")
            self.assertEqual(evidence["outcome"], "failed")

    def test_cleanup_failure_preserves_the_preparation_error(self):
        raid, stops = self.raid(failed=True, stop_error=TimeoutError("lost cleanup RPC"))
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(RuntimeError, "preparation action failed") as caught:
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])
            self.assertTrue(any("lost cleanup RPC" in note for note in caught.exception.__notes__))
            evidence = json.loads((Path(root) / "buffs-cleanup.json").read_text())
            self.assertEqual(evidence["errors"][0]["error_type"], "TimeoutError")
            self.assertEqual(evidence["phase_failure"]["error_type"], "RuntimeError")

    def test_success_retains_acknowledged_cleanup_evidence(self):
        raid, stops = self.raid()
        with tempfile.TemporaryDirectory() as root:
            result = prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])
            self.assertEqual(set(result), {"Tank", "Healer"})
            evidence = json.loads((Path(root) / "buffs-cleanup.json").read_text())
            self.assertEqual(evidence["errors"], [])
            self.assertEqual(evidence["acknowledged"], ["Tank", "Healer"])
            self.assertEqual(evidence["outcome"], "completed")

    def test_negative_acknowledgement_is_not_success(self):
        raid, stops = self.raid()
        original = raid.lua.side_effect

        def lua(name, code):
            result = original(name, code)
            return False if name == "Tank" and operation(code)[0] == "stop" else result

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(RuntimeError, "not acknowledged"):
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "rest")
            self.assertEqual(stops, ["Tank", "Healer"])

    def test_interrupt_during_cleanup_still_attempts_later_actors(self):
        interrupted = KeyboardInterrupt()
        raid, stops = self.raid(stop_error=interrupted)
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(KeyboardInterrupt) as caught:
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "rest")
            self.assertIs(caught.exception, interrupted)
            self.assertEqual(stops, ["Tank", "Healer"])

    def test_primary_interrupt_is_preserved_when_cleanup_also_fails(self):
        interrupted = KeyboardInterrupt()
        raid, stops = self.raid(stop_error=TimeoutError("lost stop"))
        original = raid.lua.side_effect

        def lua(name, code):
            if operation(code)[0] == "sample":
                raise interrupted
            return original(name, code)

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(KeyboardInterrupt) as caught:
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "rest")
            self.assertIs(caught.exception, interrupted)
            self.assertEqual(stops, ["Tank", "Healer"])
            self.assertTrue(any("lost stop" in note for note in interrupted.__notes__))

    def test_evidence_write_failure_does_not_mask_primary_error(self):
        raid, stops = self.raid(failed=True)
        with tempfile.TemporaryDirectory() as root:
            with patch("raid_tactics.lab.write_json", side_effect=[None, None, OSError("disk unavailable")]):
                with self.assertRaisesRegex(RuntimeError, "preparation action failed") as caught:
                    prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])
            self.assertTrue(any("disk unavailable" in note for note in caught.exception.__notes__))

    def test_lost_spawn_reply_still_attempts_remote_owned_cleanup(self):
        raid, stops = self.raid()
        original = raid.lua.side_effect
        failure = TimeoutError("Healer spawn response lost")

        def lua(name, code):
            if name == "Healer" and operation(code)[0] == "start":
                raise failure
            return original(name, code)

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(TimeoutError) as caught:
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertIs(caught.exception, failure)
            self.assertEqual(stops, ["Tank", "Healer"])
            saved = json.loads((Path(root) / "buffs-cleanup.json").read_text())
            self.assertNotIn("Healer", saved["task_ids"])
            self.assertEqual(saved["remote_task_ids"]["Healer"], [22])

    def test_exception_without_add_note_keeps_original_failure(self):
        class LegacyError(Exception):
            add_note = None

        primary = LegacyError("Preparation RPC failed")
        raid, stops = self.raid(stop_error=TimeoutError("stop failed"))
        original = raid.lua.side_effect

        def lua(name, code):
            if operation(code)[0] == "sample":
                raise primary
            return original(name, code)

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root, patch("sys.stderr") as stderr:
            with self.assertRaises(LegacyError) as caught:
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertIs(caught.exception, primary)
            self.assertEqual(stops, ["Tank", "Healer"])
            self.assertEqual(primary.preparation_cleanup_errors[0]["character"], "Tank")
            self.assertTrue(stderr.write.called)

    def test_stale_owner_is_reported_without_claiming_stop_success(self):
        raid, stops = self.raid()
        original = raid.lua.side_effect

        def lua(name, code):
            value = original(name, code)
            if name == "Tank" and operation(code)[0] == "stop":
                return {"owner": operation(code)[1], "stopped": False, "reason": "ownership_changed"}
            return value

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(RuntimeError, "ownership_changed"):
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])

    def test_ownership_intent_is_saved_before_any_start_request(self):
        raid, _ = self.raid()
        original = raid.lua.side_effect
        with tempfile.TemporaryDirectory() as root:
            def lua(name, code):
                intent = json.loads((Path(root) / "buffs-ownership.json").read_text())
                self.assertEqual(intent["owner"], operation(code)[1])
                return original(name, code)

            raid.lua.side_effect = lua
            prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")

    def test_slow_preparation_can_finish_after_180_wall_seconds(self):
        raid, stops = self.raid()
        raid.speed, raid.phase_done = .1, False
        clock = [0.0]

        def sleep(_):
            clock[0] = 208.0
            raid.game_ms, raid.phase_done = 20800, True

        with tempfile.TemporaryDirectory() as root, \
                patch("raid_tactics.time.monotonic", side_effect=lambda: clock[0]), \
                patch("raid_tactics.time.sleep", side_effect=sleep):
            result = prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(len(result), 2)
            self.assertEqual(stops, ["Tank", "Healer"])
            timing = json.loads((Path(root) / "buffs-cleanup.json").read_text())["timing"]
            self.assertEqual(timing["game_seconds"], 20.8)
            self.assertEqual(timing["wall_seconds"], 208)

    def test_fast_preparation_expires_on_game_time(self):
        raid, stops = self.raid()
        raid.speed, raid.phase_done, raid.game_ms = 2, False, 181000
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(TimeoutError, "180 game seconds"):
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])

    def test_stalled_clock_hits_wall_watchdog_then_uses_fresh_cleanup_deadlines(self):
        raid, stops = self.raid()
        raid.phase_done = False
        clock, cleanup_deadlines = [0.0], []
        original = raid.lua.side_effect

        def lua(name, code):
            if operation(code)[0] == "stop":
                from windows_lab import _deadline
                cleanup_deadlines.append(_deadline.get())
            return original(name, code)

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root, \
                patch("raid_tactics.time.monotonic", side_effect=lambda: clock[0]), \
                patch("raid_tactics.time.sleep", side_effect=lambda _: clock.__setitem__(0, 376)):
            with self.assertRaisesRegex(TimeoutError, "wall watchdog"):
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])
            self.assertEqual(cleanup_deadlines, [388, 388])

    def test_changed_owner_cannot_reuse_an_old_done_observation(self):
        raid, stops = self.raid()
        original = raid.lua.side_effect

        def lua(name, code):
            if name == "Healer" and operation(code)[0] == "sample":
                return {"owned": False}
            return original(name, code)

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(RuntimeError, "ownership changed"):
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])

    def test_bad_start_reply_still_checks_the_remote_claim(self):
        raid, stops = self.raid()
        original = raid.lua.side_effect

        def lua(name, code):
            if name == "Tank" and operation(code)[0] == "start":
                return None
            return original(name, code)

        raid.lua.side_effect = lua
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(RuntimeError, "start was not acknowledged"):
                prepare_phase(raid, {"Tank": {}, "Healer": {}}, Path(root), "buffs")
            self.assertEqual(stops, ["Tank", "Healer"])

    def test_bad_game_budget_fails_before_any_game_request(self):
        raid, _ = self.raid()
        with tempfile.TemporaryDirectory() as root:
            for budget in (True, 0, -1, float("nan"), float("inf")):
                with self.subTest(budget=budget), self.assertRaises(ValueError):
                    prepare_phase(raid, {"Tank": {}}, Path(root), "buffs", budget)
            raid.lua.assert_not_called()


if __name__ == "__main__":
    unittest.main()
