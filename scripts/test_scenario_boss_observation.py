"""Read-only status regressions for the raid's cold hub/boss lookup failure."""
import contextlib
import copy
import io
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from scenario import Scenario


class BossObservationTests(unittest.TestCase):
    def setUp(self):
        self.scenario = Scenario.__new__(Scenario)
        self.scenario.mode = "raid"
        self.scenario.service = "scenario-raid"
        self.scenario.directory = Path("unused-read-only-status-fixture")
        self.scenario.state = {"phase": "ready", "rpc_port": 19080, "viewer_port": 19081}
        self.scenario.plan = {"scenario": {"Goal": "checkpoints"}}
        self.scenario.names = ["Raider" + str(i) for i in range(10)]
        self.scenario.save = Mock()
        self.map_id = 533
        self.boss = {"guid": "17379391229720003283", "entry": 15956, "alive": True}
        self.cached_replies = []
        self.discovery_replies = []
        self.calls = {"cached": [], "discovery": [], "actor": []}
        self.scenario.lua = self.lua

    def lua(self, name, code):
        if code.startswith("return units.get("):
            kind, replies = "cached", self.cached_replies
        elif "units.nearby" in code:
            kind, replies = "discovery", self.discovery_replies
        else:
            self.calls["actor"].append((name, code))
            index = self.scenario.names.index(name)
            others = [str(i + 1) for i in range(10) if i != index]
            return {"guid": str(index + 1), "visible_players": others, "level": 80, "alive": True,
                    "health": {"current": 100, "max": 100}, "combat": False, "position": {"map": self.map_id},
                    "tasks": [], "group": {"raid": True, "members": [{"guid": g} for g in others]}}
        self.calls[kind].append((name, code))
        if not replies:
            self.fail("Unexpected additional " + kind + " boss observation")
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return copy.deepcopy(reply)

    def status(self):
        with patch("scenario.lab.owned", return_value=True), patch("scenario.lab.sql", return_value="0"), \
                patch("scenario.lab.write_json") as write, patch("scenario.kill_evidence", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()):
            result = self.scenario.status()
        return result, write

    def test_hub_does_not_query_cached_or_scan_nearby_npcs_for_an_unobservable_boss(self):
        self.map_id = 0
        self.scenario.state["boss_guid"] = self.boss["guid"]
        result, _ = self.status()
        self.assertIsNone(result["boss"])
        self.assertFalse(result["live_verified"])
        self.assertEqual(self.calls["cached"], [])
        self.assertEqual(self.calls["discovery"], [])
        self.scenario.save.assert_not_called()

    def test_valid_cached_boss_requires_one_direct_read_and_no_discovery(self):
        self.scenario.state["boss_guid"] = self.boss["guid"]
        self.cached_replies = [self.boss]
        result, _ = self.status()
        self.assertTrue(result["live_verified"])
        self.assertEqual(len(self.calls["cached"]), 1)
        self.assertEqual(self.calls["discovery"], [])
        self.scenario.save.assert_not_called()

    def test_missing_cached_boss_is_discovered_once_and_new_identity_is_saved(self):
        self.scenario.state["boss_guid"] = "old-instance-guid"
        self.cached_replies = [None]
        self.discovery_replies = [self.boss]
        result, _ = self.status()
        self.assertTrue(result["live_verified"])
        self.assertEqual(len(self.calls["cached"]), 1)
        self.assertEqual(len(self.calls["discovery"]), 1)
        self.assertEqual(self.scenario.state["boss_guid"], self.boss["guid"])
        self.scenario.save.assert_called_once()

    def test_cached_guid_for_another_creature_cannot_establish_boss_readiness(self):
        self.scenario.state["boss_guid"] = "wrong-guid"
        self.cached_replies = [{"guid": "wrong-guid", "entry": 123, "alive": True}]
        self.discovery_replies = [self.boss]
        result, _ = self.status()
        self.assertEqual(result["boss"]["entry"], 15956)
        self.assertEqual(len(self.calls["discovery"]), 1)
        self.assertEqual(self.scenario.state["boss_guid"], self.boss["guid"])

    def test_cold_discovery_retries_one_static_read_and_preserves_retry_evidence(self):
        self.discovery_replies = [RuntimeError("wow:1: context deadline exceeded"), self.boss]
        result, _ = self.status()
        self.assertTrue(result["live_verified"])
        self.assertEqual(len(self.calls["discovery"]), 2)
        self.assertEqual(result["observation_retries"], [{"character": self.scenario.names[0],
            "reason": "script_context_timeout", "attempts": 2, "query": "discover_boss"}])

    def test_cold_cached_read_retries_without_falling_back_to_a_broad_scan(self):
        self.scenario.state["boss_guid"] = self.boss["guid"]
        self.cached_replies = [RuntimeError("context deadline exceeded"), self.boss]
        result, _ = self.status()
        self.assertTrue(result["live_verified"])
        self.assertEqual(len(self.calls["cached"]), 2)
        self.assertEqual(self.calls["discovery"], [])
        self.assertEqual(result["observation_retries"][0]["query"], "cached_boss")

    def test_repeated_boss_timeout_remains_a_failure_without_writing_success(self):
        self.discovery_replies = [RuntimeError("context deadline exceeded"), RuntimeError("context deadline exceeded")]
        with patch("scenario.lab.owned", return_value=True), patch("scenario.lab.write_json") as write:
            with self.assertRaisesRegex(RuntimeError, "context deadline exceeded"):
                self.scenario.status()
        self.assertEqual(len(self.calls["discovery"]), 2)
        write.assert_not_called()
        self.scenario.save.assert_not_called()

    def test_other_errors_are_not_retried_or_relabelled_as_no_boss(self):
        self.discovery_replies = [RuntimeError("invalid session")]
        with patch("scenario.lab.owned", return_value=True), patch("scenario.lab.write_json") as write:
            with self.assertRaisesRegex(RuntimeError, "invalid session"):
                self.scenario.status()
        self.assertEqual(len(self.calls["discovery"]), 1)
        write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
