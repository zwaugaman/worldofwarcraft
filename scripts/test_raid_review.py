import copy
import unittest

from raid_review import compare, review


def fixture():
    def event(t, src, amount, kind="spell", dst="boss", spell=75):
        return {"t": t, "src": {"guid": src}, "dst": {"guid": dst},
                "amount": amount, "kind": kind, "spell": spell}
    log = [event(999, "a", 9000), event(1000, "a", 100),
           event(2000, "b", 200), event(3000, "a", 50, "heal", "a", 42),
           event(11000, "a", 300), event(11001, "a", 8000)]
    return {"instance": "raid-b", "event_window": {"start_ms": 900000, "end_ms": 905000},
        "baseline": {"boss": {"guid": "boss", "entry": 15956, "health": 1000},
                     "actors": {"A": {"guid": "a", "simulation_speed": 2}}},
        "combat_end": {"boss": {"guid": "boss", "health": 600},
                       "actors": {"A": {"guid": "a", "alive": True, "probe": {
                           "started_ms": 1000,
                           "attempts": [{"op": "auto_shot", "outcome": {"ok": False,
                               "id": 3, "error": {"code": "wait_timeout"}}}]}}}},
        "metrics": {"A": {"measured_start_ms": 1000, "measured_end_ms": 11000,
                          "endpoint_verified": True, "alive_at_end": True, "combat_log": log,
                          "damage": 400, "boss_damage": 400, "healing": 50}},
        "kill_confirmed": False, "infrastructure_passed": True,
        "restored": {"instance": "raid-b", "restored": True}}


class ReviewTests(unittest.TestCase):
    def test_simulation_bounds_exclude_cleanup_and_spectators_at_double_speed(self):
        result = review(fixture())
        actor = result["actors"]["A"]
        self.assertEqual(actor["damage"], 400)
        self.assertEqual(actor["healing"], 50)
        self.assertEqual(actor["game_seconds"], 10)
        self.assertEqual(actor["dps"], 40)
        self.assertEqual(actor["excluded_outside_window"], 2)
        self.assertEqual(result["simulation_speeds"], [2])
        self.assertEqual(result["evidence_gaps"], [])

    def test_native_effect_does_not_resolve_timed_out_request(self):
        actor = review(fixture())["actors"]["A"]
        self.assertEqual(actor["effects_by_spell"]["75"]["events"], 2)
        self.assertEqual(actor["request_outcomes"], {"unresolved_wait": 1})
        self.assertEqual(actor["unresolved_waits"][0]["request_id"], 3)
        self.assertNotIn("confirmed", actor["unresolved_waits"][0])

    def test_survival_and_cleanup_never_imply_kill(self):
        result = review(fixture())
        self.assertTrue(result["all_alive_at_observed_endpoint"])
        self.assertTrue(result["reported_infrastructure_passed"])
        self.assertFalse(result["reported_kill_confirmed"])
        self.assertNotIn("raid_won", result)
        self.assertEqual(result["boss_health_decrease"], 400)

    def test_pre_pull_failure_does_not_create_zero_dps_combat_comparison(self):
        report = fixture()
        del report["combat_end"]["actors"]["A"]["probe"]["started_ms"]
        report["metrics"]["A"].update(combat_log=[],damage=0,boss_damage=0,healing=0)
        report["samples"] = [{"boss": None}]
        result = review(report)
        self.assertFalse(result["combat_observed"])
        self.assertFalse(result["actors"]["A"]["combat_controller_started"])
        self.assertIsNone(result["actors"]["A"]["dps"])

    def test_boss_reset_does_not_erase_earlier_observed_health_loss(self):
        report = fixture()
        report["samples"] = [{"boss":{"guid":"boss","health":400,"in_combat":True}}]
        report["combat_end"]["boss"]["health"] = 1000
        result = review(report)
        self.assertEqual(result["boss_health_decrease"],0)
        self.assertEqual(result["lowest_sampled_boss_health"],400)
        self.assertTrue(result["boss_health_recovered_after_low"])
        self.assertFalse(result["reported_kill_confirmed"])

    def test_stale_or_conflicting_endpoint_suppresses_survival_and_rates(self):
        for change in ("snapshot", "alive", "flag"):
            with self.subTest(change=change):
                report = fixture()
                if change == "snapshot":
                    report["combat_end"]["snapshot_unconfirmed"] = True
                elif change == "alive":
                    report["combat_end"]["actors"]["A"]["alive"] = False
                else:
                    report["metrics"]["A"]["endpoint_verified"] = False
                result = review(report)
                self.assertIsNone(result["all_alive_at_observed_endpoint"])
                self.assertIsNone(result["actors"]["A"]["dps"])
                self.assertEqual(result["actors"]["A"]["damage"], 400)

    def test_missing_window_log_or_identity_cannot_become_zero_dps_success(self):
        for field in ("bounds", "log", "identity"):
            with self.subTest(field=field):
                report = fixture()
                if field == "bounds":
                    report["metrics"]["A"]["measured_start_ms"] = True
                elif field == "log":
                    del report["metrics"]["A"]["combat_log"]
                else:
                    del report["baseline"]["actors"]["A"]["guid"]
                    del report["combat_end"]["actors"]["A"]["guid"]
                result = review(report)
                self.assertIsNone(result["actors"]["A"]["dps"])
                self.assertTrue(result["evidence_gaps"])

    def test_invalid_amount_and_metric_mismatch_are_visible(self):
        report = fixture()
        report["metrics"]["A"]["combat_log"].append({"t": 5000, "src": {"guid": "a"},
            "kind": "spell", "amount": float("nan")})
        report["metrics"]["A"]["damage"] = 999
        actor = review(report)["actors"]["A"]
        self.assertIsNone(actor["dps"])
        self.assertEqual(len(actor["evidence_gaps"]), 2)

    def test_changed_actor_identity_cannot_produce_comparable_rates(self):
        report = fixture()
        report["combat_end"]["actors"]["A"]["guid"] = "replacement"
        actor = review(report)["actors"]["A"]
        self.assertIsNone(actor["dps"])
        self.assertIn("actor identity changed between baseline and endpoint", actor["evidence_gaps"])

    def test_concurrency_requires_realm_and_matches_its_restoration(self):
        single = fixture()
        outer = {"realms": {"raid-b": single, "default": copy.deepcopy(single)},
                 "restored": [{"instance": "raid-b", "restored": True}]}
        del single["restored"]
        with self.assertRaisesRegex(ValueError, "Select --realm"):
            review(outer)
        self.assertTrue(review(outer, "raid-b")["reported_restored"])

    def test_comparison_uses_game_rates_and_requires_same_roster_encounter(self):
        current = review(fixture())
        old = fixture()
        old["metrics"]["A"]["measured_end_ms"] = 21000
        # The previously excluded event is now in the measured window.
        old["metrics"]["A"].update(damage=8400, boss_damage=8400)
        previous = review(old)
        comparison = compare(current, previous)
        self.assertEqual(comparison["actors"]["A"]["dps_change"], -380)
        self.assertFalse(comparison["causal_improvement_proven"])
        previous["encounter_entry"] = 1
        with self.assertRaises(ValueError):
            compare(current, previous)

    def test_controller_source_change_is_explicit_in_combined_trial(self):
        old = fixture(); old["source_sha256"] = {"anubrekhan_tactics.lua":"before"}
        new = fixture(); new["source_sha256"] = {"anubrekhan_tactics.lua":"after"}
        result = compare(review(new),review(old))
        self.assertEqual(result["recorded_source_changes"]["anubrekhan_tactics.lua"],
                         {"previous":"before","current":"after"})
        self.assertFalse(result["causal_improvement_proven"])


if __name__ == "__main__":
    unittest.main()
