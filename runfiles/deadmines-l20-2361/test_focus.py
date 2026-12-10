import json
from pathlib import Path
import tempfile
import unittest
from focus import choose_focus, NativeKills


def enemy(guid, hp, fleeing=False, alive=True):
    return {"guid": guid, "health": hp, "max_health": 1000, "fleeing": fleeing, "alive": alive, "distance": 10}


class FocusTests(unittest.TestCase):
    def test_runner_kept_after_it_leaves_the_threat_list(self):
        observed = {"runner": enemy("runner", 100, True), "add": enemy("add", 1000)}
        self.assertEqual(choose_focus("runner", observed, {"add": observed["add"]}, {"runner", "add"}), "runner")

    def test_observed_death_allows_the_next_target(self):
        observed = {"runner": enemy("runner", 0, True, False), "add": enemy("add", 1000)}
        self.assertEqual(choose_focus("runner", observed, {"add": observed["add"]}, set(observed)), "add")

    def test_disappearance_does_not_mean_death(self):
        self.assertEqual(choose_focus("runner", {}, {}, {"runner"}), "runner")

    def test_native_kill_confirms_death_after_disappearance(self):
        self.assertIsNone(choose_focus("runner", {}, {}, {"runner"}, {"runner"}))

    def test_engaged_runner_takes_priority_over_a_healthy_target(self):
        observed = {"runner": enemy("runner", 100, True), "add": enemy("add", 1000)}
        self.assertEqual(choose_focus("add", observed, observed, set(observed)), "runner")

    def test_unrelated_fleeing_creature_does_not_start_a_pull(self):
        self.assertIsNone(choose_focus(None, {"unrelated": enemy("unrelated", 10, True)}, {}, set()))

    def test_incremental_kill_reader_preserves_partial_lines_and_rejects_damage(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mage.events.jsonl"
            kill = {"t": 200, "type": "party_kill", "data": {"victim": {"guid": "runner", "entry": 644}}}
            data = json.dumps(kill).encode()
            path.write_bytes(json.dumps({"t": 200, "type": "damage", "data": {"victim": {"guid": "add"}}}).encode() + b"\n" + data[:20])
            ledger = NativeKills(Path(tmp), 100, {644: "boss"})
            self.assertEqual(ledger.poll(), {})
            with path.open("ab") as f:
                f.write(data[20:] + b"\n")
            self.assertEqual(set(ledger.poll()), {644})
            self.assertEqual(ledger.guids, {"runner"})
            self.assertEqual(set(ledger.poll()), {644})


if __name__ == "__main__":
    unittest.main()
