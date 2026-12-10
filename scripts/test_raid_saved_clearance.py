"""Focused saved-instance proof, game-clock and immutable-routing regressions."""
import contextlib
import copy
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

import raid_saved_clearance as clearance


def fixture():
    names = ["Player" + chr(65 + i) for i in range(10)]
    actors, bindings = {}, []
    for i, name in enumerate(names):
        guid = str(i + 3)
        actors[name] = {"guid": guid, "alive": True, "combat": False, "now_ms": 1000000 + i,
                        "position": {"map": 533, "x": 3250.8, "y": -3477, "z": 287.1}}
        bindings.append({"name": name, "guid": guid, "character_map": 533, "character_instance": 7,
                         "online": 1, "bound_instance": 7, "instance_map": 533, "difficulty": 0})
    spawns = []
    for spawn, entry, x, y in ((127838, 15974, 3186.77, -3469.85), (127855, 15975, 3186.77, -3481.41),
                                (127856, 15975, 3178.13, -3481.23), (127869, 15976, 3194.29, -3476.28)):
        spawns.append({"spawn_id": spawn, "entry": entry, "map": 533, "x": x, "y": y, "z": 287.077,
                       "respawn_map": 533, "respawn_instance": 7, "respawn_time": 1700})
    scan = {**copy.deepcopy(actors[names[0]]), "actor": names[0], "now_ms": 1000010, "units": []}
    return {"realm": "audit-b", "names": names, "native_actors": actors, "bindings": bindings,
            "spawns": spawns, "scan": scan, "observation_errors": [], "provenance": {"realm": "audit-b"}}


class SavedClearanceTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = fixture()

    def audit(self, minimum=0):
        return clearance.audit_saved_clearance(self.snapshot, minimum)

    def codes(self):
        return {e["code"] for e in self.audit()["errors"]}

    def test_future_saved_rows_prove_the_four_spawns_without_local_kill_history_or_corpses(self):
        before = copy.deepcopy(self.snapshot)
        report = self.audit()
        self.assertTrue(report["passed"])
        self.assertEqual(report["bound_instance"], 7)
        self.assertEqual(len(report["identities"]), 10)
        self.assertEqual(report["identities"][0]["realm"], "audit-b")
        self.assertEqual({s["spawn_id"] for s in report["spawns"]}, {127838, 127855, 127856, 127869})
        self.assertEqual(report["source"]["kind"], "saved_snapshot")
        self.assertEqual(self.snapshot, before)

    def test_horizon_uses_final_native_game_time_and_strictly_future_respawns(self):
        report = self.audit(600)
        self.assertTrue(report["passed"])
        self.assertAlmostEqual(report["clock"]["horizon_game_seconds"], 1600.01)
        self.assertAlmostEqual(report["spawns"][0]["remaining_game_seconds"], 699.99)
        self.assertFalse(self.audit(700)["passed"])
        self.snapshot["scan"]["now_ms"] = 1000000
        for actor in self.snapshot["native_actors"].values():
            actor["now_ms"] = 1000000
        self.assertFalse(self.audit(700)["passed"])  # equality at 1700 is insufficient

    def test_missing_expired_and_stale_respawn_times_fail(self):
        for value in (None, 0, 999, 1000, True, "1700", float("nan")):
            with self.subTest(value=value):
                self.snapshot["spawns"][0]["respawn_time"] = value
                self.assertFalse(self.audit()["spawns_passed"])
                self.assertIn("respawn_horizon", self.codes())

    def test_native_guid_realm_life_combat_and_map_are_required(self):
        name = self.snapshot["names"][0]
        original = copy.deepcopy(self.snapshot["native_actors"][name])
        for change in ({"guid": "0"}, {"guid": "99"}, {"realm": "other"}, {"alive": False}, {"alive": None},
                       {"combat": True}, {"combat": None}, {"position": {"map": 0, "x": 1, "y": 2, "z": 3}}):
            with self.subTest(change=change):
                self.snapshot["native_actors"][name] = {**original, **change}
                self.assertFalse(self.audit()["passed"])

    def test_ten_names_cannot_replace_unique_guid_identity_or_a_complete_roster(self):
        names = self.snapshot["names"]
        self.snapshot["native_actors"][names[1]]["guid"] = self.snapshot["native_actors"][names[0]]["guid"]
        self.assertIn("guid_identity", self.codes())
        del self.snapshot["native_actors"][names[2]]
        self.assertIn("actor_set", self.codes())

    def test_bad_or_incomplete_binding_rows_fail_closed(self):
        original = copy.deepcopy(self.snapshot["bindings"][0])
        for field, value in (("guid", "999"), ("character_map", 0), ("online", 0), ("online", True),
                             ("character_instance", 8), ("bound_instance", None), ("bound_instance", 8),
                             ("instance_map", 0), ("difficulty", 1), ("difficulty", None)):
            with self.subTest(field=field, value=value):
                self.snapshot["bindings"][0] = {**original, field: value}
                self.assertFalse(self.audit()["bindings_passed"])
        self.snapshot["bindings"][0] = original
        self.snapshot["bindings"].pop()
        self.assertFalse(self.audit()["bindings_passed"])

    def test_duplicate_names_in_bindings_and_respawns_from_another_instance_fail(self):
        self.snapshot["bindings"][1] = copy.deepcopy(self.snapshot["bindings"][0])
        self.assertFalse(self.audit()["bindings_passed"])
        self.snapshot = fixture()
        self.snapshot["spawns"][0]["respawn_instance"] = 8
        self.assertIn("respawn_binding", self.codes())
        self.snapshot["spawns"][0]["respawn_instance"] = 7
        self.snapshot["spawns"][0]["respawn_map"] = None
        self.assertIn("respawn_binding", self.codes())

    def test_missing_extra_duplicate_or_mismatched_static_spawns_fail(self):
        for change in ("missing", "extra", "duplicate", "entry", "map", "position"):
            with self.subTest(change=change):
                self.snapshot = fixture()
                if change == "missing": self.snapshot["spawns"].pop()
                elif change == "extra": self.snapshot["spawns"].append(dict(self.snapshot["spawns"][0], spawn_id=999))
                elif change == "duplicate": self.snapshot["spawns"][1] = copy.deepcopy(self.snapshot["spawns"][0])
                elif change == "entry": self.snapshot["spawns"][0]["entry"] = 15975
                elif change == "map": self.snapshot["spawns"][0]["map"] = 0
                else: self.snapshot["spawns"][0]["x"] = 3400
                self.assertFalse(self.audit()["spawns_passed"])

    def test_final_clock_is_required_and_cannot_precede_any_actor_sample(self):
        for value in (None, 0, 999999, True, float("nan"), float("inf")):
            with self.subTest(value=value):
                self.snapshot["scan"]["now_ms"] = value
                self.assertFalse(self.audit()["clock_passed"])
                self.assertIsNone(self.audit()["clock"]["horizon_game_seconds"])
        self.snapshot = fixture()
        del self.snapshot["native_actors"][self.snapshot["names"][1]]["now_ms"]
        self.assertFalse(self.audit()["clock_passed"])

    def test_scan_identity_coverage_and_result_must_be_observed(self):
        for change in ({"guid": "99"}, {"actor": "Outside"}, {"realm": "other"}, {"combat": True}, {"units": None},
                       {"position": {"map": 533, "x": 3500, "y": -3476, "z": 287}}):
            with self.subTest(change=change):
                self.snapshot = fixture()
                self.snapshot["scan"].update(change)
                self.assertFalse(self.audit()["scan_passed"])

    def test_live_entrance_creature_contradicts_future_database_rows(self):
        self.snapshot["scan"]["units"] = [{"entry": 15975, "guid": "123", "health": 1,
                                           "position": {"x": 3190, "y": -3476, "z": 287}}]
        report = self.audit()
        self.assertFalse(report["passed"])
        self.assertEqual(report["scan"]["living_contradictions"][0]["health"], 1)
        self.assertIn("living_contradiction", self.codes())

    def test_missing_health_stays_unknown_and_is_never_converted_to_zero_or_a_kill(self):
        self.snapshot["scan"]["units"] = [{"entry": 15975, "guid": "123",
                                           "position": {"x": 3190, "y": -3476, "z": 287}}]
        report = self.audit()
        self.assertFalse(report["passed"])
        self.assertIsNone(report["scan"]["health_unknown"][0]["health"])
        self.assertEqual(report["scan"]["health_observed_zero"], [])
        self.assertIn("creature_health_unknown", self.codes())

    def test_zero_health_is_recorded_without_replacing_the_required_saved_rows(self):
        self.snapshot["scan"]["units"] = [{"entry": 15974, "guid": "123", "health": 0,
                                           "position": {"x": 3190, "y": -3476, "z": 287}}]
        self.assertTrue(self.audit()["passed"])
        self.snapshot["spawns"] = []
        self.assertFalse(self.audit()["passed"])

    def test_other_packs_and_unrelated_species_are_not_entrance_contradictions(self):
        self.snapshot["scan"]["units"] = [{"entry": 15975, "health": 90000,
                                           "position": {"x": 3200, "y": -3573, "z": 287}},
                                          {"entry": 7432, "health": 15000,
                                           "position": {"x": 3250, "y": -3477, "z": 287}}]
        self.assertTrue(self.audit()["passed"])

    def test_unknown_entrance_creature_position_and_capture_errors_fail(self):
        self.snapshot["scan"]["units"] = [{"entry": 15975, "health": 0}]
        self.assertIn("creature_position_unknown", self.codes())
        self.snapshot = fixture()
        self.snapshot["observation_errors"].append({"stage": "identity", "error": "changed"})
        self.assertFalse(self.audit()["observation_passed"])

    def test_missing_or_wrong_realm_provenance_and_unknown_error_state_fail(self):
        for value in (None, {}, {"realm": "other"}):
            with self.subTest(value=value):
                self.snapshot["provenance"] = value
                self.assertFalse(self.audit()["observation_passed"])
        self.snapshot = fixture()
        del self.snapshot["observation_errors"]
        self.assertFalse(self.audit()["observation_passed"])

    def test_malformed_native_or_binding_identity_is_unknown_instead_of_a_crash(self):
        self.snapshot["bindings"][0]["name"] = {}
        self.assertFalse(self.audit()["bindings_passed"])
        self.snapshot = fixture()
        self.snapshot["native_actors"][self.snapshot["names"][0]] = ["invalid"]
        report = self.audit()
        self.assertFalse(report["passed"])
        self.assertFalse(report["actors_passed"])

    def test_invalid_horizon_is_rejected_before_any_capture(self):
        for value in (None, True, False, -1, "60", float("nan"), float("inf"), 10**400):
            with self.subTest(value=value), patch.object(clearance, "capture_saved_clearance") as capture:
                with self.assertRaisesRegex(ValueError, "finite nonnegative"):
                    clearance.verify_saved_clearance(Mock(), value)
                with self.assertRaises(ValueError):
                    self.audit(value)
                capture.assert_not_called()

    def test_verify_returns_report_and_raw_replayable_observations(self):
        with patch.object(clearance, "capture_saved_clearance", return_value=self.snapshot) as capture:
            report = clearance.verify_saved_clearance(Mock(), 600)
        capture.assert_called_once()
        self.assertTrue(report["passed"])
        self.assertEqual(report["source"]["kind"], "live_read_only")
        self.assertIs(report["observations"], self.snapshot)
        self.assertEqual(clearance.audit_saved_clearance(report["observations"], 600)["source"]["kind"], "saved_snapshot")

    def raid(self):
        raid = Mock()
        raid.name, raid.directory, raid.port = "audit-b", Path("unused"), 19080
        raid.ports, raid.io_deadline = {"mysql": 33333}, time.monotonic() + 100
        raid.actors = [{"Char": n} for n in self.snapshot["names"]]
        raid.actor_workers = contextlib.nullcontext
        def lua(name, code):
            self.assertIn(code, (clearance.ACTOR_QUERY, clearance.SCAN_QUERY))
            if code == clearance.SCAN_QUERY:
                return copy.deepcopy(self.snapshot["scan"])
            return copy.deepcopy(self.snapshot["native_actors"][name])
        raid.lua = Mock(side_effect=lua)
        raid.collect = lambda callback, stage: ({a["Char"]: callback(a) for a in raid.actors}, [])
        return raid

    def records(self):
        return {s: {"pid": i, "exe": s + ".exe", "created": 100} for i, s in enumerate(("mysql", "scenario-raid", "world"), 1)}

    def query(self, raid, sql, provenance):
        self.assertTrue(sql.startswith("SELECT "))
        self.assertNotIn(";", sql)
        if "c.name,c.guid" in sql:
            return [[str(r[k]) for k in ("name", "guid", "character_map", "character_instance", "online", "bound_instance", "instance_map", "difficulty")]
                    for r in self.snapshot["bindings"]]
        self.assertIn("r.instanceId=7", sql)
        return [[str(r[k]) for k in ("spawn_id", "entry", "map", "x", "y", "z", "respawn_map", "respawn_instance", "respawn_time")]
                for r in self.snapshot["spawns"]]

    def test_capture_uses_only_static_observations_and_restores_callers_deadline(self):
        raid = self.raid()
        previous = raid.io_deadline
        with patch("windows_lab.read_json", return_value=self.records()), patch("windows_lab.record_owned", return_value=True), \
                patch("windows_lab.select_instance", side_effect=AssertionError("must not select global realm")), \
                patch.object(clearance, "_query", side_effect=self.query) as query:
            report = clearance.verify_saved_clearance(raid, 600)
        self.assertTrue(report["passed"])
        self.assertEqual(query.call_count, 2)
        self.assertEqual(raid.lua.call_count, 11)
        self.assertEqual(raid.io_deadline, previous)
        self.assertEqual(report["source"]["provenance"]["mysql_port"], 33333)

    def test_database_failure_is_retained_and_does_not_trigger_writes_or_fallback_selection(self):
        raid = self.raid()
        previous = raid.io_deadline
        with patch("windows_lab.read_json", return_value=self.records()), patch("windows_lab.record_owned", return_value=True), \
                patch.object(clearance, "_query", side_effect=TimeoutError("bounded SELECT timeout")) as query:
            report = clearance.verify_saved_clearance(raid)
        self.assertFalse(report["passed"])
        self.assertEqual(query.call_count, 1)  # no instance guess for spawn query
        self.assertEqual(report["observations"]["observation_errors"][0]["stage"], "bindings")
        self.assertEqual(raid.io_deadline, previous)

    def test_changed_service_identity_or_unowned_initial_service_fails(self):
        raid = self.raid()
        before, after = self.records(), self.records()
        after["world"]["created"] = 101
        with patch("windows_lab.read_json", side_effect=[before, after]), patch("windows_lab.record_owned", return_value=True), \
                patch.object(clearance, "_query", side_effect=self.query):
            report = clearance.verify_saved_clearance(raid)
        self.assertFalse(report["passed"])
        self.assertIn("identity", {e["stage"] for e in report["observations"]["observation_errors"]})
        raid.lua.reset_mock()
        with patch("windows_lab.read_json", return_value=before), patch("windows_lab.record_owned", return_value=False):
            self.assertFalse(clearance.verify_saved_clearance(raid)["passed"])
        raid.lua.assert_not_called()

    def test_database_query_uses_exact_owned_port_hidden_piped_select_and_rejects_writes(self):
        raid = self.raid()
        record = self.records()
        provenance = []
        with patch("windows_lab.read_json", return_value=record), patch("windows_lab.record_owned", return_value=True), \
                patch("windows_lab.listener_pid", return_value=record["mysql"]["pid"]), \
                patch("subprocess.run", return_value=Mock(stdout="ok\t1\n")) as run:
            self.assertEqual(clearance._query(raid, "SELECT 1", provenance), [["ok", "1"]])
        command, options = run.call_args.args[0], run.call_args.kwargs
        self.assertIn("--port=33333", command)
        self.assertEqual(options["input"], "SELECT 1")
        self.assertNotIn("stdin", options)
        self.assertTrue(options["close_fds"])
        self.assertEqual(provenance[0]["mysql_port"], 33333)
        with patch("windows_lab.read_json") as read:
            for sql in ("UPDATE anything SET x=1", "SELECT 1; DELETE FROM anything"):
                with self.assertRaises(ValueError): clearance._query(raid, sql, [])
            read.assert_not_called()
        with patch("windows_lab.read_json", return_value=record), patch("windows_lab.record_owned", return_value=True), \
                patch("windows_lab.listener_pid", return_value=999), patch("windows_lab.run") as run:
            with self.assertRaises(RuntimeError): clearance._query(raid, "SELECT 1", [])
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
