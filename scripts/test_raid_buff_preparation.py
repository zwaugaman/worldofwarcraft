"""Fresh target-side buff evidence and bounded timeout recovery, without a game."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from raid_tactics import buff_configs, prepare_buffs


SPELLS = {"Righteous Fury": 25780, "Devotion Aura": 48942, "Seal of Vengeance": 31801,
          "Blessing of Sanctuary": 20911, "Blessing of Wisdom": 48936,
          "Ice Armor": 43008, "Arcane Brilliance": 43002}


def aura(spell, caster_guid, **extra):
    long=spell in (43002,43008,31801)
    return {"spell": spell, "caster": {"guid": caster_guid}, "harmful": False,
            "seconds_left": 3000 if long else 500, "duration": 3600 if long else 600, **extra}


class BuffPreparationTests(unittest.TestCase):
    def setUp(self):
        self.clock=SimpleNamespace(game_ms=1000,wall=0,speed=1)
        def sleep(seconds):
            self.clock.wall+=seconds
            self.clock.game_ms+=seconds*self.clock.speed*1000
        sleeping=patch("raid_tactics.time.sleep",side_effect=sleep)
        monotonic=patch("raid_tactics.time.monotonic",side_effect=lambda:self.clock.wall)
        sleeping.start(); monotonic.start()
        self.addCleanup(sleeping.stop); self.addCleanup(monotonic.stop)

    def raid(self, mage=False):
        actors = [{"Char": "Fenold", "Spec": "protpaladin", "Class": "paladin"},
                  {"Char": "Ethelhild", "Spec": "observed_target", "Class": "priest"}]
        states = {"Fenold": {"guid": "3", "class": "paladin", "now_ms": 1000, "auras": [
            aura(i, "3") for i in (25780, 48942, 31801, 20911)]},
            "Ethelhild": {"guid": "5", "class": "priest", "now_ms": 1000, "auras": []}}
        if mage:
            actors.append({"Char": "Mage", "Spec": "frost", "Class": "mage"})
            states["Mage"] = {"guid": "6", "class": "mage", "now_ms": 1000,
                              "auras": [aura(43002, "6"), aura(48936, "3")]}
            for name in ("Fenold","Ethelhild"):
                states[name]["auras"].append(aura(43002,"6"))
        raid = SimpleNamespace(actors=actors, roles={"Fenold": "Tank", "Ethelhild": "Healer", "Mage": "DPS"},
                               observations=states, roster_reads=0)

        def lua(name, code):
            if "spells.find" in code:
                return {"guid": states[name]["guid"], "spells": SPELLS.copy()}
            self.assertIn("auras=me.auras()", code)
            self.assertNotIn("units.", code)
            return {**copy.deepcopy(states[name]),"now_ms":self.clock.game_ms,
                    "simulation_speed":self.clock.speed}

        def each(fn):
            raid.roster_reads += 1
            if getattr(raid,"on_observation",None):
                raid.on_observation()
            return {a["Char"]: fn(a) for a in raid.actors}

        raid.lua, raid.each = lua, each
        return raid

    def failed_phase(self, directory, configs, *, code="timeout", cleanup_errors=None, owner="phase-owner"):
        rows = {}
        for name, config in configs.items():
            failures = [{"name": b["name"], "target": b["target"],
                         "result": {"ok": False, "op": "act.cast", "error": {"code": code}}}
                        for b in config["buffs"] if name == "Fenold" and b["spell"] == 48936]
            rows[name] = {"task_id": 4, "tasks": [], "state": {
                "owner": owner, "results": failures, "done": bool(failures),
                **({"error": "required_buff_refused"} if failures else {})}}
        for filename, data in (
            ("buff-actions.json", rows),
            ("buff-actions-ownership.json", {"owner": owner, "characters": list(configs)}),
            ("buff-actions-cleanup.json", {"owner": owner, "errors": cleanup_errors or [],
                                            "acknowledged": list(configs)}),
        ):
            (directory / filename).write_text(json.dumps(data), encoding="utf-8")

    def satisfy(self, raid, configs):
        by_guid = {v["guid"]: v for v in raid.observations.values()}
        for config in configs.values():
            for buff in config["buffs"]:
                by_guid[buff["target"]]["auras"].append(aura(buff["spell"], buff["caster"]))

    def test_target_self_spell_and_caster_filter_not_caster_cached_view(self):
        raid = self.raid()
        raid.observations["Ethelhild"]["auras"] = [aura(48936, "3")]
        self.assertEqual(buff_configs(raid), {})
        for wrong in (aura(48936, "other"), aura(48935, "3"), aura(48936, "3", seconds_left=0),
                      aura(48936, "3", caster={}), aura(48936, "3", harmful=True)):
            with self.subTest(wrong=wrong):
                raid.observations["Ethelhild"]["auras"] = [wrong]
                configs = buff_configs(raid)
                self.assertEqual(configs["Fenold"]["buffs"], [{"name": "Blessing of Wisdom", "target": "5",
                                                              "spell": 48936, "caster": "3"}])

    def test_permanent_auras_are_present_without_a_fabricated_timer(self):
        raid = self.raid()
        raid.observations["Ethelhild"]["auras"] = [aura(48936, "3", seconds_left=None, duration=None)]
        self.assertEqual(buff_configs(raid), {})

    def test_confirmed_timeout_state_is_not_recast_or_relabelled(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                self.failed_phase(where, configs)
                self.satisfy(raid, configs)
                raise original

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                report = prepare_buffs(raid, directory)
            self.assertEqual(execute.call_count, 1)
            self.assertEqual(report["state"], "postconditions_observed_after_timeout")
            self.assertFalse(report["timed_out_requests_relabelled"])
            self.assertTrue(report["timeout_postconditions"][0]["aura_present"])
            self.assertFalse(json.loads((directory / "buff-actions.json").read_text())["Fenold"]
                             ["state"]["results"][0]["result"]["ok"])

    def test_retry_contains_only_still_missing_buffs_on_other_actors(self):
        raid = self.raid(mage=True)
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                if label == "buff-actions":
                    self.failed_phase(where, configs)
                    raid.observations["Ethelhild"]["auras"].append(aura(48936, "3"))
                    raise original
                self.assertEqual(label, "buff-retry-actions")
                self.assertEqual(set(configs), {"Mage"})
                self.assertEqual([b["name"] for b in configs["Mage"]["buffs"]], ["Ice Armor"])
                self.satisfy(raid, configs)

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                report = prepare_buffs(raid, directory)
            self.assertEqual(execute.call_count, 2)
            self.assertNotIn("Fenold", report["retry_plan"])

    def test_unresolved_timeout_buff_is_not_recast_after_settling_budget(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                if label == "buff-actions":
                    self.failed_phase(where, configs)
                    raise original
                self.fail("An unresolved effect must not be cast again")

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid, directory)
            self.assertIs(caught.exception,original)
            self.assertEqual(execute.call_count, 1)
            report=json.loads((directory/"buff-postconditions.json").read_text())
            self.assertFalse(report["timeout_postconditions"][0]["aura_present"])
            self.assertGreaterEqual(report["timeout_settling"]["timing"]["game_seconds"],15)
            self.assertNotIn("retry_plan",report)

    def test_a_second_timeout_preserves_the_first_failure_and_does_not_loop(self):
        raid = self.raid(mage=True)
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                if label == "buff-actions":
                    self.failed_phase(where, configs)
                    raid.observations["Ethelhild"]["auras"].append(aura(48936,"3"))
                    raise original
                raise RuntimeError("retry action failed")

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid, directory)
            self.assertIs(caught.exception, original)
            self.assertEqual(execute.call_count, 2)
            saved = json.loads((directory / "buff-postconditions.json").read_text())
            self.assertIn("retry action failed", saved["recovery_failure"]["message"])

    def test_other_errors_never_enter_timeout_recovery(self):
        for code in ("wait_timeout", "no_power", "not_known", "dont_report"):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as root:
                directory, raid = Path(root), self.raid()
                original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

                def phase(_, configs, where, label):
                    self.failed_phase(where, configs, code=code)
                    raise original

                with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                    with self.assertRaises(RuntimeError) as caught:
                        prepare_buffs(raid, directory)
                self.assertIs(caught.exception, original)
                self.assertEqual(execute.call_count, 1)
                self.assertEqual(raid.roster_reads, 1)

    def test_unconfirmed_cleanup_prevents_a_retry(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                self.failed_phase(where, configs, cleanup_errors=[{"character": "Fenold"}])
                raise original

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid, directory)
            self.assertIs(caught.exception, original)
            self.assertEqual(execute.call_count, 1)

    def test_missing_fresh_observation_preserves_timeout_and_prevents_retry(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                self.failed_phase(where, configs)
                raid.observations["Ethelhild"]["auras"] = None
                raise original

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid, directory)
            self.assertIs(caught.exception, original)
            self.assertEqual(execute.call_count, 1)

    def test_nominal_phase_success_without_aura_is_not_preparation_success(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.prepare_phase") as execute:
            with self.assertRaisesRegex(RuntimeError, "postconditions were not observed"):
                prepare_buffs(raid, Path(root))
            self.assertEqual(execute.call_count, 1)

    def test_already_observed_buffs_do_not_issue_a_phase(self):
        raid = self.raid()
        raid.observations["Ethelhild"]["auras"] = [aura(48936, "3")]
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.prepare_phase") as execute:
            self.assertEqual(prepare_buffs(raid, Path(root))["state"], "already_observed")
            execute.assert_not_called()

    def test_normal_success_requires_a_fresh_final_postcondition(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            with patch("raid_tactics.prepare_phase", side_effect=lambda _, configs, *_args: self.satisfy(raid, configs)) as execute:
                report = prepare_buffs(raid, Path(root))
            self.assertEqual(report["state"], "postconditions_observed")
            self.assertEqual(execute.call_count, 1)

    def test_wrong_caster_cannot_end_settling_or_start_a_retry(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                if label == "buff-actions":
                    self.failed_phase(where, configs)
                    raid.observations["Ethelhild"]["auras"] = [aura(48936, "other-paladin")]
                    raise original
                self.fail("Wrong caster cannot authorize another cast")

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid, directory)
            self.assertIs(caught.exception, original)
            self.assertEqual(execute.call_count, 1)
            self.assertIn("remain unresolved", original.buff_recovery_failure["message"])

    def test_late_target_self_effect_settles_at_slow_normal_and_fast_speed(self):
        for speed in (.1,1,10):
            with self.subTest(speed=speed), tempfile.TemporaryDirectory() as root:
                self.clock.game_ms,self.clock.wall,self.clock.speed=1000,0,speed
                raid=self.raid(mage=True)
                raid.on_observation=lambda: raid.observations["Ethelhild"].update(
                    auras=[aura(43002,"6")]+([aura(48936,"3")] if self.clock.game_ms>=11000 else []))
                directory=Path(root)
                original=RuntimeError(f"buff-actions: preparation action failed; see {directory}")
                def phase(_,configs,where,label):
                    if label=="buff-actions":
                        self.failed_phase(where,configs)
                        raise original
                    self.assertEqual(set(configs),{"Mage"})
                    self.satisfy(raid,configs)
                with patch("raid_tactics.prepare_phase",side_effect=phase) as execute:
                    report=prepare_buffs(raid,directory)
                self.assertEqual(execute.call_count,2)
                self.assertTrue(report["timeout_postconditions"][0]["aura_present"])
                self.assertAlmostEqual(report["timeout_settling"]["timing"]["game_seconds"],10)
                self.assertAlmostEqual(self.clock.wall,10/speed)
                self.assertNotIn("Fenold",report["retry_plan"])
                self.assertFalse(report["timeout_results"][0]["result"]["ok"])

    def test_completed_driver_timeout_still_requires_fresh_target_self_proof(self):
        raid=self.raid()
        raid.on_observation=lambda: raid.observations["Ethelhild"].update(
            auras=[aura(48936,"3")] if self.clock.game_ms>=6000 else [])
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root)
            def phase(_,configs,where,label):
                self.failed_phase(where,configs)
                p=where/"buff-actions.json"; data=json.loads(p.read_text())
                for value in data.values():
                    value["state"].pop("error",None); value["state"]["done"]=True
                p.write_text(json.dumps(data))
            with patch("raid_tactics.prepare_phase",side_effect=phase) as execute:
                report=prepare_buffs(raid,directory)
            self.assertEqual(execute.call_count,1)
            self.assertEqual(report["state"],"postconditions_observed_after_timeout")
            self.assertTrue(report["timeout_postconditions"][0]["aura_present"])
            self.assertFalse(report["timeout_results"][0]["result"]["ok"])

    def test_stalled_game_clock_expires_wall_watchdog_without_recast(self):
        raid=self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root)
            original=RuntimeError(f"buff-actions: preparation action failed; see {directory}")
            def phase(_,configs,where,label):
                self.failed_phase(where,configs); raise original
            with patch("raid_tactics.time.sleep",side_effect=lambda seconds:setattr(self.clock,"wall",self.clock.wall+seconds)), \
                    patch("raid_tactics.prepare_phase",side_effect=phase) as execute:
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid,directory)
            self.assertIs(caught.exception,original)
            self.assertEqual(execute.call_count,1)
            self.assertIn("wall watchdog",original.buff_recovery_failure["message"])

    def test_driver_advisory_cannot_replace_target_self_postcondition(self):
        raid=self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root)
            def phase(_,configs,where,label):
                self.failed_phase(where,configs)
                path=where/"buff-actions.json"; data=json.loads(path.read_text())
                for value in data.values():
                    value["state"].pop("error",None); value["state"]["done"]=True
                    for row in value["state"]["results"]:
                        row["timeout_postcondition"]={"advisory":True,"observed":True}
                path.write_text(json.dumps(data))
            with patch("raid_tactics.prepare_phase",side_effect=phase) as execute:
                with self.assertRaisesRegex(RuntimeError,"remain unresolved"):
                    prepare_buffs(raid,directory)
            self.assertEqual(execute.call_count,1)
            report=json.loads((directory/"buff-postconditions.json").read_text())
            self.assertNotIn("state",report)
            self.assertFalse(report["timeout_postconditions"][0]["aura_present"])

    def test_clock_regression_or_speed_change_stops_settling(self):
        for kind in ("backwards","speed"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as root:
                self.clock.game_ms,self.clock.wall,self.clock.speed=1000,0,1
                raid=self.raid(); directory=Path(root)
                def observe():
                    if raid.roster_reads>=3:
                        if kind=="speed": self.clock.speed=2
                        else: self.clock.game_ms=-1000
                raid.on_observation=observe
                original=RuntimeError(f"buff-actions: preparation action failed; see {directory}")
                def phase(_,configs,where,label):
                    self.failed_phase(where,configs); raise original
                with patch("raid_tactics.prepare_phase",side_effect=phase) as execute:
                    with self.assertRaises(RuntimeError) as caught: prepare_buffs(raid,directory)
                self.assertIs(caught.exception,original)
                self.assertEqual(execute.call_count,1)
                self.assertRegex(original.buff_recovery_failure["message"],"speed changed|backwards")

    def test_changed_target_identity_prevents_retry(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                self.failed_phase(where, configs)
                raid.observations["Ethelhild"]["guid"] = "replacement"
                raise original

            with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid, directory)
            self.assertIs(caught.exception, original)
            self.assertEqual(execute.call_count, 1)

    def test_stale_cleanup_owner_and_outer_deadline_errors_do_not_retry(self):
        for kind in ("stale_owner", "deadline"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as root:
                directory, raid = Path(root), self.raid()
                original = (RuntimeError(f"buff-actions: preparation action failed; see {directory}")
                            if kind == "stale_owner" else TimeoutError("wall watchdog expired"))

                def phase(_, configs, where, label):
                    self.failed_phase(where, configs)
                    if kind == "stale_owner":
                        path = where / "buff-actions-cleanup.json"
                        data = json.loads(path.read_text())
                        data["owner"] = "previous-phase"
                        path.write_text(json.dumps(data), encoding="utf-8")
                    raise original

                with patch("raid_tactics.prepare_phase", side_effect=phase) as execute:
                    with self.assertRaises(type(original)) as caught:
                        prepare_buffs(raid, directory)
                self.assertIs(caught.exception, original)
                self.assertEqual(execute.call_count, 1)

    def test_evidence_write_failure_does_not_replace_the_first_error(self):
        raid = self.raid()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            original = RuntimeError(f"buff-actions: preparation action failed; see {directory}")

            def phase(_, configs, where, label):
                self.failed_phase(where, configs, code="no_power")
                raise original

            with patch("raid_tactics.prepare_phase", side_effect=phase), \
                    patch("raid_tactics.lab.write_json", side_effect=OSError("disk unavailable")):
                with self.assertRaises(RuntimeError) as caught:
                    prepare_buffs(raid, directory)
            self.assertIs(caught.exception, original)
            self.assertEqual(original.buff_evidence_error["message"], "disk unavailable")


if __name__ == "__main__":
    unittest.main()
