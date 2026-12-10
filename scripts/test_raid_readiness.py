"""Readiness regressions for failures seen in native preparation and shared realms."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import raid_readiness as readiness


def fixture():
    specs = list(readiness.SPEC_ROLES)
    # SPEC_ROLES contains one entry for every member of the ten-person preset.
    assert len(specs) == 10
    plan = {"scenario": {"Agents": []}, "roles": {}}
    snapshot = {"instance": "audit-test", "actors": {}, "group_database": [], "observation_errors": []}
    policies = {}
    for index, spec in enumerate(specs):
        name, guid = "Player" + chr(65 + index), str(index + 1)
        role, cls = readiness.SPEC_ROLES[spec], readiness.SPEC_CLASSES[spec]
        kit = {"Level": 80, "Gear": {}, "Items": [{"Entry": 33447, "Count": 10}]}
        actor = {"Char": name, "Class": cls, "Spec": spec, "Kit": kit}
        plan["scenario"]["Agents"].append(actor)
        plan["roles"][name] = role
        slots = sorted(readiness.CORE_SLOTS, key=readiness.SLOT_INDEX.get)
        if role == "Tank" or spec == "combat":
            slots.append("off_hand")
        if spec == "marksmanship":
            slots.append("ranged")
        items = []
        for slot in slots:
            pos = readiness.SLOT_INDEX[slot]
            entry = 10000 + pos
            kit["Gear"][slot] = entry
            item = {"bag": 255, "bag_slot": pos, "equipped": True, "entry": entry, "name": "Item " + slot,
                    "slot": "finger" if slot.startswith("finger") else "trinket" if slot.startswith("trinket") else slot,
                    "class": "armor", "subclass": 4, "quality": "rare", "usable": True, "count": 1,
                    "item_level": 200, "required_level": 80}
            if slot in readiness.BODY_SLOTS or slot in ("main_hand", "off_hand"):
                item.update(durability=80, max_durability=80)
            if slot == "main_hand" or (slot == "off_hand" and spec == "combat"):
                item.update(slot="one_hand", **{"class": "weapon"})
            elif slot == "off_hand":
                item.update(slot="shield", subclass=6)
            elif slot == "ranged":
                item.update(slot="ranged", subclass=3, **{"class": "weapon"})
            items.append(item)
        # Equipped=true also describes bags; common starting shirts are cosmetic.
        items.extend([{"bag": 255, "bag_slot": 19, "equipped": True, "entry": 4499, "name": "Bag", "slot": "bag"},
                      {"bag": 255, "bag_slot": 3, "equipped": True, "entry": 38, "name": "Shirt", "quality": "common"},
                      {"bag": 255, "bag_slot": 23, "entry": 33447, "name": "Potion", "count": 10}])
        if spec == "marksmanship":
            items.append({"bag": 19, "bag_slot": 0, "entry": 52021, "class": "projectile", "subclass": 3, "usable": True, "count": 100})
        ranks = [{"rank": 5, "max_rank": 5} for _ in range(14)] + [{"rank": 1, "max_rank": 1}]
        policies[spec] = [{"tree": "Main", "points": 71}]
        state = {"guid": guid, "realm": "audit-test", "level": 80, "class": cls, "alive": True, "combat": False,
                 "position": {"map": 533}, "health": {"current": 25000, "max": 25000},
                 "power": {"type": {"warrior": "rage", "rogue": "energy"}.get(cls, "mana"), "current": 100, "max": 100},
                 "talents": {"rank_source": "server_talent_info", "points": 0, "trees": [{"name": "Main", "talents": ranks}]},
                 "stats": {"armor": 23000, "defense_rating": 519, "defense_skill_base": 400,
                           "bonus_healing": 1400, "spell_power": 1400, "attack_power": 2000, "melee_dps": 300,
                           "ranged_attack_power": 2500, "ranged_dps": 300,
                           "unknown": {"effective_defense_skill": "not replicated", "defense_skill_temporary_bonus": "not observed"}},
                 "items": items, "tasks": [{"id": 5, "state": "done"}],
                 "capabilities": {name: {"required_id": ident, "known": True} for name, ident in readiness.REQUIRED_SPELLS[spec].items()},
                 "boss": {"guid": "17379391229720003283", "entry": 15956, "alive": True, "in_combat": False}}
        if spec in ("affliction", "marksmanship"):
            state["pet_info"] = {"guid": str(1000 + index), "level": 80, "health": {"current": 100, "max": 100},
                                 "spells": [{"id": 1, "name": "Pet attack"}]}
        snapshot["actors"][name] = state
        snapshot["group_database"].append({"name": name, "guid": guid, "group_guid": "50", "difficulty": 0, "online": 1})
    for name, state in snapshot["actors"].items():
        other = [{"name": n, "guid": s["guid"]} for n, s in snapshot["actors"].items() if n != name]
        state.update(group={"raid": True, "members": other}, visible_players=[m["guid"] for m in other])
    return plan, snapshot, policies


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.plan, self.snapshot, self.policies = fixture()

    def name(self, spec):
        return next(a["Char"] for a in self.plan["scenario"]["Agents"] if a["Spec"] == spec)

    def actor(self, spec):
        return self.snapshot["actors"][self.name(spec)]

    def item(self, spec, slot):
        return next(i for i in self.actor(spec)["items"] if i.get("bag") == 255 and i.get("bag_slot") == readiness.SLOT_INDEX[slot])

    def audit(self):
        return readiness.audit(self.plan, self.snapshot, self.policies)

    def codes(self, spec):
        return {issue["code"] for issue in self.audit()["actors"][self.name(spec)]["issues"]}

    def test_complete_observations_pass_without_inventing_combat_suitability_or_mutating_inputs(self):
        before = copy.deepcopy((self.plan, self.snapshot, self.policies))
        report = self.audit()
        self.assertTrue(report["passed"])
        self.assertFalse(report["combat_suitability_verified"])
        self.assertEqual((self.plan, self.snapshot, self.policies), before)
        self.assertIn("tank_survivability_unverified", self.codes("protwarrior"))

    def test_actual_position_handles_two_fingers_trinkets_cosmetics_and_equipped_bags(self):
        report = self.audit()["actors"][self.name("protwarrior")]
        self.assertTrue(report["equipment_passed"])
        self.assertIn("finger1", report["equipment"])
        self.assertIn("finger2", report["equipment"])
        self.assertNotIn("shirt", report["equipment"])
        self.assertNotIn("bag", report["equipment"])

    def test_item_in_bag_cannot_satisfy_missing_equipment_slot(self):
        item = self.item("protwarrior", "main_hand")
        item.update(bag_slot=25)  # still equipped=true is deliberately insufficient
        self.assertIn("slot_missing", self.codes("protwarrior"))
        self.assertFalse(self.audit()["equipment_passed"])

    def test_duplicate_slot_and_changed_kit_are_not_silently_accepted(self):
        self.actor("combat")["items"].append(copy.deepcopy(self.item("combat", "off_hand")))
        self.assertIn("duplicate_slot", self.codes("combat"))
        self.item("combat", "head")["entry"] = 99999
        self.assertIn("kit_mismatch", self.codes("combat"))

    def test_omitted_zero_current_durability_means_broken_but_no_durability_on_ring_is_valid(self):
        del self.item("protwarrior", "main_hand")["durability"]
        self.assertIn("repair_needed", self.codes("protwarrior"))
        self.assertTrue(self.audit()["actors"][self.name("holy")]["equipment_passed"])

    def test_missing_durable_metadata_worn_items_and_unloaded_templates_fail(self):
        item = self.item("protwarrior", "head")
        del item["max_durability"]
        self.assertIn("durability_unknown", self.codes("protwarrior"))
        item.update(max_durability=80, durability=79, name="")
        self.assertTrue({"repair_needed", "template_unknown"} <= self.codes("protwarrior"))

    def test_durability_floor_defaults_to_full_repair_and_allows_selected_partial_wear(self):
        item = self.item("protwarrior", "head")
        item["durability"] = 79
        before = copy.deepcopy((self.plan, self.snapshot, self.policies))
        default = self.audit()
        self.assertFalse(default["passed"])
        self.assertEqual(default["min_item_durability_fraction"], 1.0)
        check = default["actors"][self.name("protwarrior")]["equipment"]["head"]["durability_check"]
        self.assertEqual(check["fraction"], 79 / 80)
        self.assertEqual(check["status"], "below_floor")
        report = readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=0.9)
        self.assertTrue(report["passed"])
        self.assertEqual(report["min_item_durability_fraction"], 0.9)
        check = report["actors"][self.name("protwarrior")]["equipment"]["head"]["durability_check"]
        self.assertEqual((check["current"], check["maximum"], check["fraction"], check["minimum_fraction"]), (79, 80, 79 / 80, 0.9))
        self.assertEqual(check["status"], "meets_floor")
        self.assertFalse(report["combat_suitability_verified"])
        self.assertEqual((self.plan, self.snapshot, self.policies), before)

    def test_selected_durability_floor_checks_the_exact_fraction_and_reports_failure_details(self):
        for current, passed in ((71, False), (72, True), (79, True), (80, True)):
            with self.subTest(current=current):
                self.item("protwarrior", "head")["durability"] = current
                report = readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=0.9)
                self.assertEqual(report["passed"], passed)
                actor = report["actors"][self.name("protwarrior")]
                check = actor["equipment"]["head"]["durability_check"]
                self.assertEqual(check["fraction"], current / 80)
                self.assertEqual(check["passed"], passed)
                if not passed:
                    issue = next(i for i in actor["issues"] if i["code"] == "repair_needed")
                    self.assertEqual((issue["minimum_fraction"], issue["fraction"]), (0.9, 71 / 80))

    def test_broken_or_sdk_omitted_zero_durability_fails_even_with_a_small_selected_floor(self):
        item = self.item("protwarrior", "main_hand")
        for change in ({"durability": 0}, {"durability": 79, "broken": True}, {"broken": True}):
            with self.subTest(change=change):
                item.pop("durability", None)
                item.pop("broken", None)
                item.update(change)
                report = readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=0.001)
                self.assertFalse(report["equipment_passed"])
                check = report["actors"][self.name("protwarrior")]["equipment"]["main_hand"]["durability_check"]
                self.assertEqual(check["status"], "broken")
                self.assertFalse(check["passed"])
                if "durability" not in change:
                    self.assertEqual((check["current"], check["fraction"], check["current_source"]), (0, 0.0, "sdk_omitted_zero"))

    def test_unknown_invalid_and_uncertain_durability_does_not_pass_a_relaxed_floor(self):
        item = self.item("protwarrior", "head")
        for change in ({"max_durability": None}, {"max_durability": 0}, {"durability": None},
                       {"durability": True}, {"durability": -1}, {"durability": 81},
                       {"durability": 79.0}, {"max_durability": 80.0},
                       {"unknown": {"durability": None}}, {"unknown": {"max_durability": "not observed"}}):
            with self.subTest(change=change):
                item.update(durability=79, max_durability=80)
                item.pop("unknown", None)
                item.update(change)
                report = readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=0.9)
                self.assertFalse(report["passed"])
                actor = report["actors"][self.name("protwarrior")]
                self.assertIn("durability_unknown", {i["code"] for i in actor["issues"]})
                self.assertEqual(actor["equipment"]["head"]["durability_check"]["status"], "unknown")
                self.assertIsNone(actor["equipment"]["head"]["durability_check"]["fraction"])
        del item["max_durability"]
        item.pop("unknown", None)
        report = readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=0.9)
        self.assertFalse(report["equipment_passed"])

    def test_items_without_native_durability_are_not_assigned_an_invented_full_fraction(self):
        report = readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=0.9)
        self.assertTrue(report["passed"])
        for slot in ("neck", "finger1", "trinket1"):
            check = report["actors"][self.name("protwarrior")]["equipment"][slot]["durability_check"]
            self.assertTrue(check["passed"])
            self.assertEqual(check["status"], "not_applicable")
            self.assertIsNone(check["fraction"])

    def test_durability_floor_validates_arguments_before_any_live_observation(self):
        raid = Mock(plan=self.plan)
        for value in (None, True, False, 0, -0.1, 1.001, float("nan"), float("inf"), -float("inf"), "0.9", 10**400):
            with self.subTest(value=value), patch.object(readiness, "capture_raid") as capture:
                with self.assertRaisesRegex(ValueError, "finite number greater than 0 and at most 1"):
                    readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=value)
                with self.assertRaisesRegex(ValueError, "finite number greater than 0 and at most 1"):
                    readiness.check_raid(raid, self.policies, min_item_durability_fraction=value)
                capture.assert_not_called()
        for value in (0.001, 0.9, 1, 1.0):
            self.assertTrue(readiness.audit(self.plan, self.snapshot, self.policies, min_item_durability_fraction=value)["passed"])

    def test_check_raid_combines_selected_durability_and_raw_defense_floors(self):
        self.actor("protwarrior")["stats"]["defense_rating"] = 691
        self.actor("protpaladin")["stats"]["defense_rating"] = 697
        self.item("protwarrior", "head")["durability"] = 79
        raid = Mock(plan=self.plan)
        with patch.object(readiness, "capture_raid", return_value=self.snapshot) as capture:
            report, snapshot = readiness.check_raid(raid, self.policies, min_item_durability_fraction=0.9, min_tank_defense_rating=689)
        capture.assert_called_once_with(raid)
        self.assertIs(snapshot, self.snapshot)
        self.assertTrue(report["passed"])
        self.assertEqual(report["min_item_durability_fraction"], 0.9)
        self.assertTrue(report["tank_defense_rating_passed"])
        self.assertFalse(report["combat_suitability_verified"])

    def test_cli_rejects_invalid_durability_floors_before_reading_files_or_contacting_a_realm(self):
        for value in ("0", "-0.1", "1.001", "true", "nan", "inf", "-inf", "bad"):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()), \
                    patch.object(readiness, "capture") as capture, patch.object(readiness, "read") as read:
                with self.assertRaises(SystemExit) as error:
                    readiness.main(["--instance", "unowned", "--min-item-durability-fraction=" + value])
                self.assertEqual(error.exception.code, 2)
                capture.assert_not_called()
                read.assert_not_called()

    def test_offline_cli_records_selected_durability_fraction_and_keeps_default_full_repair(self):
        self.item("protwarrior", "head")["durability"] = 79
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, value in (("plan", self.plan), ("prepared", self.snapshot), ("builds", self.policies)):
                (root / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
            argv = ["--prepared", str(root / "prepared.json"), "--plan", str(root / "plan.json"), "--builds", str(root / "builds.json")]
            with patch.object(readiness, "capture", side_effect=AssertionError("must not contact live realm")):
                for extra, expected in (([], 1), (["--min-item-durability-fraction", "0.9"], 0)):
                    with self.subTest(extra=extra):
                        output = io.StringIO()
                        with contextlib.redirect_stdout(output):
                            self.assertEqual(readiness.main([*argv, *extra, "--output", str(root / "audit.json")]), expected)
                        report = json.loads(output.getvalue())
                        self.assertEqual(report["min_item_durability_fraction"], 0.9 if extra else 1.0)
                        saved = json.loads((root / "audit.json").read_text())
                        self.assertEqual(saved["min_item_durability_fraction"], report["min_item_durability_fraction"])
                        self.assertEqual(saved["actors"][self.name("protwarrior")]["equipment"]["head"]["durability_check"]["fraction"], 79 / 80)

    def test_limits_and_role_weapons_are_actual_item_checks(self):
        self.item("protpaladin", "off_hand")["slot"] = "held_in_off_hand"
        self.assertIn("tank_shield", self.codes("protpaladin"))
        self.item("combat", "head").update(quality="epic", item_level=201)
        self.assertIn("item_limits", self.codes("combat"))
        self.item("marksmanship", "ranged")["subclass"] = 19
        self.assertIn("ranged_weapon", self.codes("marksmanship"))

    def test_green_piece_is_reported_truthfully_without_relabeling_the_kit_all_blue(self):
        self.item("protwarrior", "trinket2").update(quality="uncommon", item_level=105)
        self.assertTrue(self.audit()["equipment_passed"])
        self.assertIn("uncommon_gear", self.codes("protwarrior"))

    def test_zero_unspent_does_not_hide_a_lost_allocated_rank_or_fallback_provenance(self):
        talents = self.actor("protwarrior")["talents"]
        talents["trees"][0]["talents"][-1]["rank"] = 0
        self.assertIn("talent_budget", self.codes("protwarrior"))
        talents["trees"][0]["talents"][-1]["rank"] = 1
        talents["rank_source"] = "known_spellbook"
        self.assertIn("talent_rank_source", self.codes("protwarrior"))

    def test_low_rank_heal_does_not_satisfy_required_high_rank(self):
        self.actor("holypaladin")["capabilities"]["Holy Light"] = {"required_id": 48782, "known": False,
                                                                       "best": {"id": 48781, "rank": "Rank 12"}}
        self.assertIn("required_spell", self.codes("holypaladin"))
        self.assertFalse(self.audit()["capabilities_passed"])

    def test_battle_resurrection_is_observed_separately_and_optional_by_default(self):
        report = self.audit()
        capability = report["actors"][self.name("restodruid")]["battle_resurrection"]
        self.assertIsNone(capability["known"])
        self.assertIsNone(capability["capable_and_supplied"])
        self.assertFalse(report["battle_resurrection_required"])
        self.assertTrue(report["battle_resurrection_passed"])
        self.assertTrue(report["passed"])

    def test_required_battle_resurrection_needs_both_native_high_rank_and_the_correct_seed(self):
        def strict():
            return readiness.audit(self.plan, self.snapshot, self.policies, require_battle_resurrection=True)
        self.assertFalse(strict()["passed"])
        druid = self.actor("restodruid")
        druid["capabilities"]["Rebirth"] = {"required_id": 48477, "known": True}
        self.assertFalse(strict()["battle_resurrection_passed"])
        # Gift of the Wild's Wild Spineleaf is not Rebirth's Flintweed Seed.
        druid["items"].append({"entry": 44605, "count": 40, "bag": 19, "bag_slot": 1})
        self.assertFalse(strict()["battle_resurrection_passed"])
        druid["items"].append({"entry": 44614, "count": 1, "bag": 19, "bag_slot": 2})
        self.assertTrue(strict()["passed"])
        druid["capabilities"]["Rebirth"]["known"] = False
        self.assertFalse(strict()["battle_resurrection_passed"])

    def test_optional_battle_resurrection_stock_in_future_kit_does_not_silently_change_policy(self):
        actor = next(a for a in self.plan["scenario"]["Agents"] if a["Spec"] == "restodruid")
        actor["Kit"]["Items"].append({"Entry": 44614, "Count": 10})
        report = self.audit()
        self.assertTrue(report["passed"])
        supply = next(s for s in report["actors"][actor["Char"]]["supplies"] if s["entry"] == 44614)
        self.assertFalse(supply["required"])
        self.assertEqual(supply["count"], 0)

    def test_missing_rating_is_unknown_not_zero_and_rating_is_not_effective_defense(self):
        stats = self.actor("protwarrior")["stats"]
        del stats["defense_rating"]
        stats["unknown"]["defense_rating"] = "word not observed"
        report = self.audit()
        actor = report["actors"][self.name("protwarrior")]
        self.assertFalse(actor["role_stats_passed"])
        self.assertNotIn("defense_rating", actor["role_stats"]["observed"])
        self.assertEqual(actor["role_stats"]["unknown"]["defense_rating"], "word not observed")

    def test_raw_defense_floor_is_disabled_by_default_and_blocks_observed_low_tanks_when_enabled(self):
        self.actor("protwarrior")["stats"]["defense_rating"] = 518
        self.actor("protpaladin")["stats"]["defense_rating"] = 499
        before = copy.deepcopy((self.plan, self.snapshot, self.policies))
        default = self.audit()
        self.assertTrue(default["passed"])
        self.assertFalse(default["tank_defense_rating_policy"]["enabled"])
        self.assertTrue(default["tank_defense_rating_passed"])
        self.assertEqual(default["tank_defense_rating_policy"]["tanks"], {})
        report = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)
        self.assertFalse(report["passed"])
        self.assertTrue(report["equipment_passed"])
        self.assertTrue(report["role_stats_passed"])
        self.assertFalse(report["tank_defense_rating_passed"])
        policy = report["tank_defense_rating_policy"]
        self.assertEqual(policy["minimum"], 689)
        self.assertEqual(policy["label"], "raw rating planning floor, conditional model; crit protection unverified")
        for spec, rating in (("protwarrior", 518), ("protpaladin", 499)):
            name = self.name(spec)
            self.assertEqual(policy["tanks"][name]["raw_defense_rating"], rating)
            self.assertEqual(policy["tanks"][name]["status"], "below_floor")
            self.assertIn("tank_defense_rating_below_floor", {i["code"] for i in report["actors"][name]["issues"]})
        self.assertEqual((self.plan, self.snapshot, self.policies), before)

    def test_raw_defense_floor_boundary_and_reviewed_values_preserve_unknown_effective_defense(self):
        for warrior, paladin, passed in ((688, 689, False), (689, 688, False), (689, 689, True), (691, 697, True)):
            with self.subTest(warrior=warrior, paladin=paladin):
                self.actor("protwarrior")["stats"]["defense_rating"] = warrior
                self.actor("protpaladin")["stats"]["defense_rating"] = paladin
                report = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)
                self.assertEqual(report["tank_defense_rating_passed"], passed)
                self.assertEqual(report["passed"], passed)
                self.assertFalse(report["combat_suitability_verified"])
                for spec in ("protwarrior", "protpaladin"):
                    role_stats = report["actors"][self.name(spec)]["role_stats"]
                    self.assertEqual(role_stats["unknown"]["effective_defense_skill"], "not replicated")
                    self.assertNotIn("effective_defense_skill", role_stats["observed"])

    def test_raw_defense_floor_unknown_and_invalid_observations_fail_without_becoming_zero(self):
        self.actor("protpaladin")["stats"]["defense_rating"] = 697
        for value in (None, -1, True, 689.0, "689", float("nan"), float("inf"), readiness.MAX_RAW_RATING + 1):
            with self.subTest(value=value):
                self.actor("protwarrior")["stats"]["defense_rating"] = value
                report = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)
                tank = report["tank_defense_rating_policy"]["tanks"][self.name("protwarrior")]
                self.assertFalse(report["passed"])
                self.assertEqual(tank["status"], "unknown")
                self.assertIsNone(tank["raw_defense_rating"])
        del self.actor("protwarrior")["stats"]["defense_rating"]
        tank = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)["tank_defense_rating_policy"]["tanks"][self.name("protwarrior")]
        self.assertEqual(tank["status"], "unknown")
        self.assertIsNone(tank["raw_defense_rating"])

    def test_raw_defense_floor_explicit_unknown_annotation_overrides_a_numeric_observation(self):
        for reason in ("word not observed", None, ""):
            with self.subTest(reason=reason):
                self.actor("protwarrior")["stats"].update(defense_rating=691, unknown={"defense_rating": reason})
                report = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)
                tank = report["tank_defense_rating_policy"]["tanks"][self.name("protwarrior")]
                self.assertFalse(report["tank_defense_rating_passed"])
                self.assertEqual(tank["status"], "unknown")
                self.assertEqual(tank["raw_defense_rating"], 691)
                if reason:
                    self.assertEqual(tank["reason"], reason)

    def test_raw_defense_floor_accepts_observed_zero_as_below_floor_and_ignores_non_tank_ratings(self):
        self.actor("protwarrior")["stats"]["defense_rating"] = 0
        self.actor("protpaladin")["stats"]["defense_rating"] = 697
        for actor in self.plan["scenario"]["Agents"]:
            if self.plan["roles"][actor["Char"]] != "Tank":
                del self.snapshot["actors"][actor["Char"]]["stats"]["defense_rating"]
        report = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)
        tank = report["tank_defense_rating_policy"]["tanks"][self.name("protwarrior")]
        self.assertEqual(tank["status"], "below_floor")
        self.assertEqual(tank["raw_defense_rating"], 0)
        self.actor("protwarrior")["stats"]["defense_rating"] = 691
        self.assertTrue(readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)["passed"])

    def test_raw_defense_floor_cannot_be_bypassed_by_relabeling_tank_roles(self):
        warrior, healer = self.name("protwarrior"), self.name("holy")
        self.plan["roles"].update({warrior: "Healer", healer: "Tank"})
        # Keep the 2/3/5 counts and give the false tank a high rating.
        self.actor("holy")["stats"]["defense_rating"] = 800
        report = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)
        policy = report["tank_defense_rating_policy"]
        self.assertFalse(report["tank_defense_rating_passed"])
        self.assertTrue(policy["role_errors"])
        self.assertEqual(policy["tanks"][warrior]["status"], "invalid_role")
        self.assertEqual(policy["tanks"][healer]["status"], "invalid_role")

    def test_raw_defense_floor_rejects_invalid_role_maps_and_missing_tank_spec(self):
        for change in ("unknown_role", "missing_role", "extra_role", "missing_spec", "duplicate_tank_spec"):
            with self.subTest(change=change):
                plan = copy.deepcopy(self.plan)
                warrior = self.name("protwarrior")
                if change == "unknown_role":
                    plan["roles"][warrior] = "tank"
                elif change == "missing_role":
                    del plan["roles"][warrior]
                elif change == "extra_role":
                    plan["roles"]["OutsideRoster"] = "Tank"
                elif change == "missing_spec":
                    plan["scenario"]["Agents"][0]["Spec"] = "frost"
                else:
                    plan["scenario"]["Agents"][1].update(Spec="protwarrior", Class="warrior")
                policy = readiness.audit(plan, self.snapshot, self.policies, min_tank_defense_rating=689)["tank_defense_rating_policy"]
                self.assertFalse(policy["passed"])
                self.assertTrue(policy["role_errors"])

    def test_raw_defense_floor_requires_planned_and_observed_tank_classes(self):
        self.actor("protwarrior")["stats"]["defense_rating"] = 691
        for source, value, status in (("plan", "mage", "invalid_role"), ("observation", "mage", "invalid_role"),
                                      ("observation", None, "unknown")):
            with self.subTest(source=source, value=value):
                plan, snapshot = copy.deepcopy(self.plan), copy.deepcopy(self.snapshot)
                target = plan["scenario"]["Agents"][0] if source == "plan" else snapshot["actors"][self.name("protwarrior")]
                target["Class" if source == "plan" else "class"] = value
                report = readiness.audit(plan, snapshot, self.policies, min_tank_defense_rating=689)
                self.assertEqual(report["tank_defense_rating_policy"]["tanks"][self.name("protwarrior")]["status"], status)
                self.assertFalse(report["tank_defense_rating_passed"])

    def test_raw_defense_floor_missing_tank_observation_fails_as_unknown(self):
        del self.snapshot["actors"][self.name("protwarrior")]
        report = readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=689)
        tank = report["tank_defense_rating_policy"]["tanks"][self.name("protwarrior")]
        self.assertEqual(tank["status"], "unknown")
        self.assertIsNone(tank["raw_defense_rating"])
        self.assertFalse(report["tank_defense_rating_passed"])

    def test_raw_defense_floor_argument_range_is_validated_before_observing_the_raid(self):
        raid = Mock(plan=self.plan)
        for value in (0, -1, True, False, 689.0, "689", float("nan"), float("inf"), readiness.MAX_RAW_RATING + 1):
            with self.subTest(value=value), patch.object(readiness, "capture_raid") as capture:
                with self.assertRaisesRegex(ValueError, "integer from 1"):
                    readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=value)
                with self.assertRaisesRegex(ValueError, "integer from 1"):
                    readiness.check_raid(raid, self.policies, min_tank_defense_rating=value)
                capture.assert_not_called()
        for value in (1, readiness.MAX_RAW_RATING):
            for spec in ("protwarrior", "protpaladin"):
                self.actor(spec)["stats"]["defense_rating"] = value
            self.assertTrue(readiness.audit(self.plan, self.snapshot, self.policies, min_tank_defense_rating=value)["passed"])

    def test_check_raid_forwards_the_selected_raw_defense_floor(self):
        raid = Mock(plan=self.plan)
        with patch.object(readiness, "capture_raid", return_value=self.snapshot) as capture:
            report, snapshot = readiness.check_raid(raid, self.policies, min_tank_defense_rating=689)
        capture.assert_called_once_with(raid)
        self.assertIs(snapshot, self.snapshot)
        self.assertEqual(report["tank_defense_rating_policy"]["minimum"], 689)
        self.assertFalse(report["tank_defense_rating_passed"])

    def test_cli_rejects_invalid_raw_defense_floor_before_reading_files_or_contacting_a_realm(self):
        for value in ("0", "-1", "689.0", "true", "nan", "inf", str(readiness.MAX_RAW_RATING + 1)):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()), \
                    patch.object(readiness, "capture") as capture, patch.object(readiness, "read") as read:
                with self.assertRaises(SystemExit) as error:
                    readiness.main(["--instance", "unowned", "--min-tank-defense-rating", value])
                self.assertEqual(error.exception.code, 2)
                capture.assert_not_called()
                read.assert_not_called()

    def test_offline_cli_applies_and_records_raw_defense_floor_without_native_access(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, value in (("plan", self.plan), ("prepared", self.snapshot), ("builds", self.policies)):
                (root / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
            argv = ["--prepared", str(root / "prepared.json"), "--plan", str(root / "plan.json"),
                    "--builds", str(root / "builds.json"), "--min-tank-defense-rating", "689"]
            with patch.object(readiness, "capture", side_effect=AssertionError("must not contact live realm")):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(readiness.main([*argv, "--output", str(root / "audit.json")]), 1)
                failed = json.loads(output.getvalue())
                self.assertFalse(failed["tank_defense_rating_passed"])
                self.assertEqual(json.loads((root / "audit.json").read_text())["tank_defense_rating_policy"]["minimum"], 689)
                self.actor("protwarrior")["stats"]["defense_rating"] = 691
                self.actor("protpaladin")["stats"]["defense_rating"] = 697
                (root / "prepared.json").write_text(json.dumps(self.snapshot), encoding="utf-8")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(readiness.main(argv), 0)
                passed = json.loads(output.getvalue())
                self.assertTrue(passed["tank_defense_rating_passed"])
                self.assertFalse(passed["combat_suitability_verified"])
                self.assertEqual(passed["source"]["kind"], "saved_snapshot")

    def test_health_mana_level_and_active_or_paused_tasks_block_a_pre_pull_check(self):
        for change in ({"level": 79}, {"combat": True}, {"health": {"current": 24999, "max": 25000}},
                       {"power": {"type": "mana", "current": 97, "max": 100}}, {"tasks": [{"state": "paused"}]},
                       {"tasks": [{"state": "running"}]}):
            with self.subTest(change=change):
                original = copy.deepcopy(self.actor("holy"))
                self.actor("holy").update(change)
                self.assertFalse(self.audit()["preparation_passed"])
                self.snapshot["actors"][self.name("holy")] = original

    def test_supply_exhaustion_wrong_ammo_and_dead_pet_are_separate_failures(self):
        self.actor("holy")["items"][-1]["count"] = 0
        self.assertFalse(self.audit()["supplies_passed"])
        self.actor("marksmanship")["items"][-1]["subclass"] = 2
        self.assertIn("ammunition", self.codes("marksmanship"))
        self.actor("affliction")["pet_info"]["health"]["current"] = 0
        self.assertIn("pet_not_ready", self.codes("affliction"))

    def test_living_pet_that_was_full_before_stamina_buff_is_not_ready_after_max_health_grows(self):
        self.assertTrue(self.audit()["pets_passed"])
        pet = self.actor("marksmanship")["pet_info"]
        pet["health"]["max"] = 150
        self.assertGreater(pet["health"]["current"], 0)
        self.assertFalse(self.audit()["pets_passed"])
        self.assertIn("pet_not_ready", self.codes("marksmanship"))
        pet["health"]["current"] = 150
        self.assertTrue(self.audit()["pets_passed"])

    def test_names_and_raid_size_cannot_replace_guid_identity_mutual_visibility_or_shared_boss(self):
        actor = self.actor("holy")
        for key, replacement in (("realm", "other-realm"), ("visible_players", []),
                                 ("boss", {"guid": "different", "entry": 15956, "alive": True, "in_combat": False})):
            with self.subTest(key=key):
                original = actor[key]
                actor[key] = replacement
                self.assertFalse(self.audit()["group_passed"])
                actor[key] = original
        self.snapshot["group_database"][0]["difficulty"] = 1
        self.assertFalse(self.audit()["group_passed"])

    def test_missing_actor_and_old_bare_snapshot_remain_incomplete(self):
        del self.snapshot["actors"][self.name("holy")]
        report = self.audit()
        self.assertFalse(report["passed"])
        self.assertIn("actor_not_observed", self.codes("holy"))
        self.assertFalse(readiness.audit(self.plan, self.snapshot["actors"], self.policies)["group_passed"])

    def test_bad_roster_and_duplicate_names_fail_explicitly(self):
        self.plan["roles"][self.name("holy")] = "DPS"
        self.assertTrue(self.audit()["roster_errors"])
        self.plan["scenario"]["Agents"].append(copy.deepcopy(self.plan["scenario"]["Agents"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.audit()

    def test_capture_is_read_only_retains_partial_errors_and_restores_callers_deadline(self):
        actors = self.plan["scenario"]["Agents"]
        raid = Mock(name="raid")
        raid.name, raid.actors, raid.directory, raid.port, raid.ports = "audit-test", actors, Path("unused"), 19080, {"mysql": 3306}
        previous = time.monotonic() + 100
        raid.io_deadline = previous
        raid.actor_workers = contextlib.nullcontext
        def lua(name, code):
            for forbidden in ("task.spawn", "task.stop", "spells.cast", "move.to", "items.use", "items.equip", "combat.start"):
                self.assertNotIn(forbidden, code)
            state = copy.deepcopy(self.snapshot["actors"][name])
            if "units.players" in code:
                return {key: state[key] for key in ("guid", "group", "visible_players", "boss")}
            return state
        raid.lua = lua
        raid.collect = lambda callback, stage: ({a["Char"]: callback(a) for a in actors}, [])
        record = {service: {"pid": 1, "exe": "fake.exe", "created": 100} for service in ("mysql", "scenario-raid")}
        with patch("windows_lab.read_json", return_value=record), patch.object(readiness, "group_database", side_effect=TimeoutError("bounded query")), \
                patch.object(readiness, "boss_guid_for_capture", return_value="17379391229720003283"):
            snapshot = readiness.capture_raid(raid)
        self.assertEqual(raid.io_deadline, previous)
        self.assertEqual(len(snapshot["actors"]), 10)
        self.assertEqual(snapshot["observation_errors"][0]["stage"], "group_database")

    def test_boss_discovery_skips_the_hub_without_querying_creatures_or_cache(self):
        raid = Mock()
        raid.actors = self.plan["scenario"]["Agents"]
        self.actor("protwarrior")["position"]["map"] = 0
        snapshot = {}
        with patch("windows_lab.read_json") as read:
            self.assertIsNone(readiness.boss_guid_for_capture(raid, self.snapshot["actors"], snapshot))
        raid.lua.assert_not_called()
        read.assert_not_called()
        self.assertEqual(snapshot["boss_observation"]["source"], "leader_outside_encounter_map")

    def test_valid_realm_local_cached_boss_avoids_broad_discovery(self):
        raid = Mock()
        raid.actors, raid.path = self.plan["scenario"]["Agents"], Path("unused")
        boss = self.actor("protwarrior")["boss"]
        raid.lua.return_value = boss
        snapshot = {}
        with patch("windows_lab.read_json", return_value={"boss_guid": boss["guid"]}):
            self.assertEqual(readiness.boss_guid_for_capture(raid, self.snapshot["actors"], snapshot), boss["guid"])
        self.assertEqual(raid.lua.call_count, 1)
        self.assertNotIn("units.nearby", raid.lua.call_args.args[1])
        self.assertEqual(snapshot["boss_observation"]["source"], "scenario_state_cache")

    def test_stale_or_wrong_creature_cache_discovers_once_on_the_leader(self):
        boss = self.actor("protwarrior")["boss"]
        for stale in (None, {"guid": "123", "entry": 123}):
            with self.subTest(stale=stale):
                raid = Mock()
                raid.actors, raid.path = self.plan["scenario"]["Agents"], Path("unused")
                raid.lua.side_effect = [stale, boss]
                snapshot = {}
                with patch("windows_lab.read_json", return_value={"boss_guid": "123"}):
                    self.assertEqual(readiness.boss_guid_for_capture(raid, self.snapshot["actors"], snapshot), boss["guid"])
                self.assertEqual(raid.lua.call_count, 2)
                self.assertIn("units.nearby", raid.lua.call_args_list[1].args[1])
                self.assertTrue(all(call.args[0] == self.name("protwarrior") for call in raid.lua.call_args_list))

    def test_cold_discovery_retries_only_once_and_records_the_first_read_failure(self):
        raid = Mock()
        raid.actors, raid.path = self.plan["scenario"]["Agents"], Path("unused")
        boss = self.actor("protwarrior")["boss"]
        raid.lua.side_effect = [RuntimeError("context deadline exceeded"), boss]
        snapshot = {}
        with patch("windows_lab.read_json", return_value={}):
            self.assertEqual(readiness.boss_guid_for_capture(raid, self.snapshot["actors"], snapshot), boss["guid"])
        self.assertEqual(raid.lua.call_count, 2)
        self.assertEqual(snapshot["observation_retries"][0]["query"], "discover_boss")
        for errors, expected_calls in (([RuntimeError("invalid session")], 1),
                                       ([RuntimeError("context deadline exceeded"), RuntimeError("context deadline exceeded")], 2)):
            raid.lua.reset_mock(side_effect=True)
            raid.lua.side_effect = errors
            with patch("windows_lab.read_json", return_value={}), self.assertRaises(RuntimeError):
                readiness.boss_guid_for_capture(raid, self.snapshot["actors"], {})
            self.assertEqual(raid.lua.call_count, expected_calls)

    def test_database_query_uses_exact_realm_port_and_piped_input_with_hidden_process(self):
        raid = Mock()
        raid.actors, raid.directory, raid.ports, raid.io_deadline = self.plan["scenario"]["Agents"], Path("unused"), {"mysql": 33333}, None
        process = {"pid": 123}
        with patch("windows_lab.read_json", return_value={"mysql": process}), \
                patch("windows_lab.record_owned", return_value=True), patch("windows_lab.listener_pid", return_value=123), \
                patch("subprocess.run", return_value=Mock(stdout="PlayerA\t1\t50\t0\t1\n")) as run:
            rows = readiness.group_database(raid)
        self.assertEqual(rows[0]["difficulty"], 0)
        command, options = run.call_args.args[0], run.call_args.kwargs
        self.assertIn("--port=33333", command)
        self.assertTrue(options["input"].startswith("SELECT "))
        self.assertNotIn("stdin", options)  # native reproduction: DEVNULL plus input is invalid
        self.assertTrue(options["close_fds"])

    def test_offline_cli_saves_replayable_inputs_and_cannot_overwrite_them(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            files = {"plan": self.plan, "prepared": self.snapshot, "builds": self.policies}
            for name, value in files.items():
                (root / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
            argv = ["--prepared", str(root / "prepared.json"), "--plan", str(root / "plan.json"), "--builds", str(root / "builds.json")]
            output = io.StringIO()
            with contextlib.redirect_stdout(output), patch.object(readiness, "capture", side_effect=AssertionError("must not contact live realm")):
                self.assertEqual(readiness.main([*argv, "--output", str(root / "audit.json")]), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["source"]["kind"], "saved_snapshot")
            replay = readiness.audit(json.loads((root / "audit.plan.json").read_text()), json.loads((root / "audit.snapshot.json").read_text()),
                                     json.loads((root / "audit.builds.json").read_text()))
            self.assertTrue(replay["passed"])
            strict_output = io.StringIO()
            with contextlib.redirect_stdout(strict_output):
                self.assertEqual(readiness.main([*argv, "--require-battle-resurrection"]), 1)
            self.assertTrue(json.loads(strict_output.getvalue())["battle_resurrection_required"])
            before = (root / "prepared.json").read_bytes()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(readiness.main([*argv, "--output", str(root / "prepared.json")]), 2)
            self.assertEqual((root / "prepared.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
