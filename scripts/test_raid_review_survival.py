"""Survival history must not confuse a living endpoint with no earlier death."""
import copy
import unittest

from raid_review import compare, review


def fixture():
    return {"instance": "raid-b", "baseline": {"boss": {"guid": "boss", "entry": 15956, "health": 1000},
                "actors": {"A": {"guid": "a", "simulation_speed": 2}}},
            "combat_end": {"boss": {"guid": "boss", "health": 900}, "actors": {"A": {
                "guid": "a", "now_ms": 11000, "alive": True, "probe": {"started_ms": 1000}}}},
            "metrics": {"A": {"measured_start_ms": 1000, "measured_end_ms": 11000,
                "endpoint_verified": True, "alive_at_end": True, "damage": 100, "boss_damage": 100, "healing": 0,
                "combat_log": [{"t": 2000, "src": {"guid": "a"}, "dst": {"guid": "boss"},
                                "kind": "spell", "spell": 75, "amount": 100}]}},
            "kill_confirmed": False}


def sample(t, alive, *, realm="raid-b", guid="a", counter=None):
    state = {"guid": guid, "now_ms": t, "alive": alive}
    if counter is not None:
        state["probe"] = {"battle_resurrections": counter}
    return {"realm": realm, "actors": {"A": state}}


class SurvivalHistoryTests(unittest.TestCase):
    def result(self, report):
        return review(report)["actors"]["A"]["survival_history"]

    def test_living_endpoint_after_sampled_death_and_recovery_fails_continuous_survival(self):
        report = fixture()
        report["samples"] = [sample(1000, True), sample(4000, False), sample(5000, False), sample(8000, True, counter=1)]
        report["combat_end"]["actors"]["A"]["probe"]["battle_resurrections"] = 1
        before = copy.deepcopy(report)
        result = review(report)
        history = result["actors"]["A"]["survival_history"]
        self.assertTrue(result["all_alive_at_observed_endpoint"])
        self.assertFalse(history["continuous_survival_claim"])
        self.assertTrue(history["alive_endpoint_after_dead_sample"])
        self.assertEqual(history["known_dead_observations"], 2)
        self.assertEqual(len(history["sampled_death_transitions"]), 1)
        self.assertEqual(len(history["sampled_recovery_transitions"]), 1)
        self.assertEqual(history["latest_controller_recovery_count"], 1)
        self.assertFalse(result["survival_history_summary"]["continuous_survival_claim"])
        self.assertEqual(result["survival_history_summary"]["actors_alive_at_endpoint_after_dead_sample"], ["A"])
        self.assertEqual(report, before)

    def test_alive_endpoint_after_only_a_dead_sample_still_rejects_the_claim(self):
        report = fixture()
        report["samples"] = [sample(4000, False)]
        history = self.result(report)
        self.assertEqual(history["sampled_death_transitions"], [])  # already dead at first sample
        self.assertEqual(history["sampled_recovery_transitions"], [])  # endpoint is separate
        self.assertTrue(history["alive_endpoint_after_dead_sample"])
        self.assertFalse(history["continuous_survival_claim"])

    def test_absent_empty_or_invalid_history_is_unknown_not_zero_deaths(self):
        for value in ("absent", [], None, {}):
            with self.subTest(value=value):
                report = fixture()
                if value != "absent": report["samples"] = value
                result = review(report)
                history = result["actors"]["A"]["survival_history"]
                self.assertTrue(result["all_alive_at_observed_endpoint"])
                self.assertEqual(history["sample_history_status"], "unknown")
                self.assertIsNone(history["known_dead_observations"])
                self.assertIsNone(history["sampled_death_transitions"])
                self.assertIsNone(history["sampled_recovery_transitions"])
                self.assertIsNone(history["continuous_survival_claim"])
                self.assertIsNone(history["latest_controller_recovery_count"])

    def test_all_retained_samples_alive_does_not_prove_unsampled_intervals(self):
        report = fixture()
        report["samples"] = [sample(1000, True, counter=0), sample(10000, True, counter=0)]
        history = self.result(report)
        self.assertTrue(history["all_alive_in_sampled_history"])
        self.assertEqual(history["known_dead_observations"], 0)
        self.assertIsNone(history["continuous_survival_claim"])
        self.assertEqual(history["latest_controller_recovery_count"], 0)
        self.assertEqual(history["sampled_death_transitions"], [])

    def test_missing_actor_invalid_sample_and_unknown_alive_are_visible(self):
        report = fixture()
        report["samples"] = [sample(1000, True), {"realm": "raid-b", "actors": {}}, None,
                             sample(5000, None), sample(6000, 1), sample(10000, True)]
        history = self.result(report)
        self.assertEqual(len(history["unknown_alive_observations"]), 4)
        self.assertIsNone(history["all_alive_in_sampled_history"])
        self.assertIsNone(history["continuous_survival_claim"])
        self.assertEqual(history["known_dead_observations"], 0)

    def test_transitions_across_unknown_observations_keep_the_gap_explicit(self):
        report = fixture()
        report["samples"] = [sample(1000, True), sample(3000, None), sample(4000, False),
                             sample(6000, None), sample(8000, True)]
        history = self.result(report)
        self.assertEqual(history["sampled_death_transitions"][0]["unknown_samples_between"], 1)
        self.assertEqual(history["sampled_recovery_transitions"][0]["unknown_samples_between"], 1)
        self.assertFalse(history["continuous_survival_claim"])

    def test_missing_sample_time_stays_missing_and_no_wall_time_is_substituted(self):
        report = fixture()
        report["samples"] = [sample(None, False)]
        report["samples"][0]["wall_time"] = 999999
        history = self.result(report)
        self.assertIsNone(history["first_known_sample"]["game_ms"])
        self.assertFalse(history["continuous_survival_claim"])
        self.assertTrue(history["evidence_gaps"])

    def test_cleanup_states_outside_actor_metric_bounds_do_not_become_combat_deaths(self):
        report = fixture()
        report["samples"] = [sample(999, False), sample(1000, True), sample(10000, True), sample(11001, False)]
        history = self.result(report)
        self.assertEqual(len(history["excluded_samples"]), 2)
        self.assertEqual(history["known_dead_observations"], 0)
        self.assertTrue(history["all_alive_in_sampled_history"])
        self.assertIsNone(history["continuous_survival_claim"])

    def test_missing_or_changed_guid_is_unknown_even_if_name_and_alive_match(self):
        report = fixture()
        report["samples"] = [sample(1000, True, guid=None), sample(4000, False, guid="other")]
        history = self.result(report)
        self.assertEqual(len(history["unknown_alive_observations"]), 2)
        self.assertIsNone(history["known_dead_observations"])
        self.assertIsNone(history["continuous_survival_claim"])

    def test_concurrent_realms_with_matching_actor_guids_are_not_blended(self):
        report = fixture()
        report["samples"] = [[sample(1000, False, realm="default"), sample(1000, True)],
                             [sample(5000, False, realm="default"), sample(5000, True)]]
        history = self.result(report)
        self.assertEqual(history["known_alive_observations"], 2)
        self.assertEqual(history["known_dead_observations"], 0)
        self.assertIsNone(history["continuous_survival_claim"])

    def test_outer_concurrency_history_can_be_selected_without_losing_realm_identity(self):
        report = fixture()
        outer = {"realms": {"raid-b": report}, "samples": [[sample(1000, True), sample(1000, False, realm="default")],
                                                           [sample(4000, False), sample(4000, True, realm="default")]]}
        history = review(outer, "raid-b")["actors"]["A"]["survival_history"]
        self.assertEqual(history["known_dead_observations"], 1)
        self.assertFalse(history["continuous_survival_claim"])
        outer["samples"] = [{"actors": {"A": {"guid": "a", "alive": True, "now_ms": 1000}}}]
        history = review(outer, "raid-b")["actors"]["A"]["survival_history"]
        self.assertIsNone(history["known_alive_observations"])
        self.assertIn("realm", history["unknown_alive_observations"][0]["reason"])

    def test_latest_explicit_recovery_count_is_not_a_maximum_or_an_inferred_zero(self):
        report = fixture()
        report["samples"] = [sample(1000, True, counter=1), sample(5000, True, counter=2)]
        report["combat_end"]["actors"]["A"]["probe"]["battle_resurrections"] = 0
        history = self.result(report)
        self.assertEqual(history["latest_controller_recovery_count"], 0)
        self.assertEqual(history["controller_recovery_counter"]["latest_observation"]["source"], "combat_end")
        self.assertTrue(history["controller_recovery_counter"]["positive_count_observed"])
        self.assertFalse(history["continuous_survival_claim"])
        self.assertTrue(any("decreased" in gap for gap in history["evidence_gaps"]))

    def test_invalid_or_missing_latest_counter_does_not_overwrite_an_explicit_prior_count(self):
        for value in (None, -1, True, 1.0, "1"):
            with self.subTest(value=value):
                report = fixture()
                report["samples"] = [sample(5000, True, counter=1)]
                report["combat_end"]["actors"]["A"]["probe"]["battle_resurrections"] = value
                history = self.result(report)
                self.assertEqual(history["latest_controller_recovery_count"], 1)
                self.assertEqual(len(history["controller_recovery_counter"]["invalid_observations"]), 1)

    def test_native_events_remain_unknown_and_sample_counts_are_not_native_death_counts(self):
        report = fixture()
        report["samples"] = [sample(1000, True), sample(4000, False), sample(7000, True)]
        history = self.result(report)
        self.assertFalse(history["native_events_checked"])
        self.assertIsNone(history["native_death_events"])
        self.assertIsNone(history["native_resurrection_events"])
        self.assertIn("not a native", history["sampled_death_transitions"][0]["source"])

    def test_backward_sample_clocks_do_not_create_false_recovery_edges(self):
        report = fixture()
        report["samples"] = [sample(7000, False), sample(4000, True)]
        history = self.result(report)
        self.assertEqual(history["sampled_recovery_transitions"], [])
        self.assertFalse(history["continuous_survival_claim"])
        self.assertTrue(any("backwards" in gap for gap in history["evidence_gaps"]))

    def test_effect_attribution_rates_endpoint_and_comparison_stay_compatible(self):
        plain = fixture()
        with_history = copy.deepcopy(plain)
        with_history["samples"] = [sample(1000, True), sample(4000, False), sample(7000, True)]
        baseline, current = review(plain), review(with_history)
        for key, value in baseline["actors"]["A"].items():
            if key != "survival_history": self.assertEqual(current["actors"]["A"][key], value, key)
        self.assertEqual(current["evidence_gaps"], baseline["evidence_gaps"])
        self.assertEqual(current["measured_actor_damage"], 100)
        self.assertEqual(current["actors"]["A"]["dps"], 10)
        result = compare(current, baseline)
        self.assertEqual(result["actors"]["A"]["dps_change"], 0)
        self.assertFalse(result["causal_improvement_proven"])


if __name__ == "__main__":
    unittest.main()
