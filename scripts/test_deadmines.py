import json
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from deadmines import Deadmines, confirmed_kills, event_reader_stats, party_ready, parked, ENTRANCE, verified_sdk, MovementProgress, party_together, new_pull


class EvidenceTests(unittest.TestCase):
    def test_kill_reader_decodes_only_candidate_records_and_reads_only_new_bytes(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            path = directory / "tank.events.jsonl"
            kill = lambda at: json.dumps({"t": at, "type": "party_kill", "data": {"victim": {"entry": 644}}}).encode() + b"\n"
            old = kill(100)
            path.write_bytes(json.dumps({"type": "result", "data": {"path": "x" * 1000000}}).encode() + b"\n" + old)
            self.assertEqual(set(confirmed_kills(directory)), {644})
            self.assertEqual(event_reader_stats(directory)["json_records_decoded"], 1)
            self.assertEqual(confirmed_kills(directory, 150), {})
            self.assertEqual(event_reader_stats(directory)["bytes_read"], 0)
            added = kill(200)
            with path.open("ab") as stream:
                stream.write(added)
            current = confirmed_kills(directory, 150)
            self.assertEqual(current[644]["event"]["t"], 200)
            self.assertEqual(event_reader_stats(directory)["bytes_read"], len(added))
            current[644]["event"]["t"] = 0
            self.assertEqual(confirmed_kills(directory, 150)[644]["event"]["t"], 200)

    def test_kill_reader_retries_a_split_tail_and_accepts_complete_json_without_newline(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            path = directory / "tank.events.jsonl"
            event = json.dumps({"t": 200, "type": "kill", "data": {"victim": {"entry": 643}}}).encode()
            path.write_bytes(event[:30])
            self.assertEqual(confirmed_kills(directory), {})
            with path.open("ab") as stream:
                stream.write(event[30:])
            self.assertEqual(set(confirmed_kills(directory)), {643})
            self.assertEqual(set(confirmed_kills(directory)), {643})
            self.assertEqual(event_reader_stats(directory)["bytes_read"], 0)
            with path.open("ab") as stream:
                stream.write(b"\n")
            self.assertEqual(set(confirmed_kills(directory)), {643})
            self.assertEqual(event_reader_stats(directory)["bytes_read"], len(event) + 1)

    def test_kill_reader_discards_replaced_truncated_and_deleted_file_history(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            path = directory / "tank.events.jsonl"
            def write(target, entry):
                target.write_text(json.dumps({"type": "kill", "data": {"victim": {"entry": entry}}}) + "\n")
            write(path, 644)
            self.assertEqual(set(confirmed_kills(directory)), {644})
            replacement = directory / "new-log"
            write(replacement, 643)
            replacement.replace(path)
            self.assertEqual(set(confirmed_kills(directory)), {643})
            path.write_bytes(b"")
            self.assertEqual(confirmed_kills(directory), {})
            write(path, 639)
            self.assertEqual(set(confirmed_kills(directory)), {639})
            path.unlink()
            self.assertEqual(confirmed_kills(directory), {})

    def test_kill_reader_preserves_escaped_native_envelopes_and_ignores_bad_entries(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            (directory / "tank.events.jsonl").write_bytes(
                b'{"t":1,"type":"k\\u0069ll","data":{"victim":{"entry":644}}}\n'
                b'{"type":"kill","data":{"victim":{"entry":[]}}}\n')
            self.assertEqual(set(confirmed_kills(directory)), {644})

    def test_close_party_on_different_floor_must_rejoin_before_advancing(self):
        actors = {str(i): {"alive": True, "position": {"map": 36, "x": 0, "y": 0, "z": 21}}
                  for i in range(5)}
        self.assertTrue(party_together(actors, "0", "1"))
        actors["1"]["position"]["z"] = 36
        self.assertFalse(party_together(actors, "0", "1"))
        actors["1"]["position"]["z"] = 23
        self.assertTrue(party_together(actors, "0", "1"))

    def test_new_pull_requires_positive_sight_route_and_floor_observations(self):
        unit = {"alive": True, "attackable": True, "reaction": "hostile", "distance": 17,
                "z": 21, "reachable": True, "in_sight": True}
        self.assertTrue(new_pull(unit, {"z": 21}))
        for field, value in (("z", 36), ("z", None), ("reachable", None), ("reachable", False), ("in_sight", None)):
            self.assertFalse(new_pull({**unit, field: value}, {"z": 21}))

    def test_progress_watch_uses_game_time_and_distinguishes_party_waiting(self):
        watch = MovementProgress()
        actor = {"position": {"x": 0, "y": 0, "z": 0}, "now_ms": 0,
                 "driver": {"phase": "advancing"}, "in_combat": False}
        self.assertFalse(watch.stalled(actor))
        actor["now_ms"] = 40000
        self.assertFalse(watch.stalled(actor))
        actor["now_ms"] = 41000
        self.assertTrue(watch.stalled(actor))
        actor["position"]["x"] = 2
        self.assertFalse(watch.stalled(actor))
        actor["driver"]["phase"] = "resting"
        actor["now_ms"] = 90000
        self.assertFalse(watch.stalled(actor))
    def test_sdk_candidate_requires_matching_hash_and_native_image_before_launch(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "azsdk.exe"
            path.write_bytes(b"MZtest candidate")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(verified_sdk(path, digest), path.resolve())
            for invalid in (None, "0" * 64):
                with self.assertRaises(ValueError):
                    verified_sdk(path, invalid)
            path.write_bytes(b"not a native image")
            with self.assertRaises(ValueError):
                verified_sdk(path, hashlib.sha256(path.read_bytes()).hexdigest())
    def test_current_attempt_does_not_reuse_a_kill_from_an_earlier_instance_run(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            events = [
                {"t": 100, "type": "party_kill", "data": {"victim": {"entry": 643}}},
                {"t": 210, "type": "kill", "data": {"victim": {"entry": 642}}},
                {"t": 220, "type": "party_kill", "data": {"victim": {"entry": 644}}},
                {"type": "party_kill", "data": {"victim": {"entry": 639}}},
            ]
            (directory / "tank.events.jsonl").write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
            self.assertEqual(set(confirmed_kills(directory, since_ms=200)), {644})
            self.assertEqual(set(confirmed_kills(directory)), {643, 644, 639})

    def test_end_of_clock_is_not_a_safe_handoff_while_combat_or_travel_remains(self):
        actors = {str(i): {"alive": True, "position": {"map": 36, **ENTRANCE}, "in_combat": False,
                           "threats": []} for i in range(5)}
        self.assertTrue(parked(actors))
        actors["0"]["in_combat"] = True
        self.assertFalse(parked(actors))
        actors["0"]["in_combat"] = False
        actors["1"]["position"] = {"map": 36, "x": -134, "y": -405, "z": 58}
        self.assertFalse(parked(actors))
    def test_same_map_and_membership_do_not_prove_shared_instance(self):
        actors = {str(i): {"guid": str(i), "level": 20, "alive": True, "position": {"map": 36},
            "group": {"members": [None] * 4, "raid": False}, "visible_players": [],
            "required_spells": {"core": {"id": 1}}} for i in range(5)}
        self.assertFalse(party_ready(actors))
        for actor in actors.values():
            actor["visible_players"] = list(actors)
        self.assertTrue(party_ready(actors))
        actors["0"]["required_spells"]["core"] = False
        self.assertFalse(party_ready(actors))
    def test_damage_and_disappearance_do_not_establish_a_boss_kill(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            path = directory / "tank.events.jsonl"
            path.write_text(json.dumps({"type": "damage", "data": {"victim": {"entry": 639}}}) + "\n", encoding="utf-8")
            self.assertEqual(confirmed_kills(directory), {})
            with path.open("a", encoding="utf-8") as stream:
                stream.write("partial line\n")
                stream.write(json.dumps({"type": "state", "data": []}) + "\n")
                stream.write(json.dumps({"type": "kill", "data": {"victim": "unloaded"}}) + "\n")
                stream.write("[]\n")
                stream.write(json.dumps({"type": "party_kill", "data": {"victim": {"entry": 644}}}) + "\n")
            kills = confirmed_kills(directory)
            self.assertEqual(set(kills), {644})
            self.assertEqual(kills[644]["file"], str(path))

    def test_invalid_game_window_fails_before_reading_or_mutating_live_state(self):
        dungeon = Deadmines.__new__(Deadmines)
        dungeon.status = Mock(side_effect=AssertionError("live state must not be touched"))
        for value in (0, -1, 1801, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                dungeon.run(value)
        dungeon.status.assert_not_called()

    def test_failed_cleanup_and_final_observation_preserve_combat_and_try_every_actor(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            dungeon = Deadmines.__new__(Deadmines)
            dungeon.directory = directory
            dungeon.lua = Mock(side_effect=[TimeoutError("lost RPC"), True, False])
            dungeon.status = Mock(side_effect=TimeoutError("lost final observation"))
            report = {"observations": [{"combat": "preserved"}], "cleanup_errors": []}
            dungeon.finish_attempt(report, directory, ["tank", "healer", "mage"], "owner")
            saved = json.loads((directory / "report.json").read_bytes())
            self.assertEqual(dungeon.lua.call_count, 3)
            self.assertEqual(saved["observations"], report["observations"])
            self.assertEqual([e["character"] for e in saved["cleanup_errors"]], ["tank", "mage"])
            self.assertIn("after_unconfirmed", saved)

    def test_failed_window_can_logout_a_quiet_owned_party_without_claiming_it_parked(self):
        with tempfile.TemporaryDirectory() as root:
            dungeon = Deadmines.__new__(Deadmines)
            dungeon.directory = Path(root)
            dungeon.names = list("abcde")
            dungeon.lua = Mock(return_value=True)
            dungeon.status = Mock(return_value={"characters": {n: {"alive": True, "in_combat": False,
                "threats": []} for n in dungeon.names}})
            dungeon.disconnect_party = Mock()
            dungeon.offline = Mock(return_value=True)
            report = {"cleanup_errors": [], "error": {"message": "watchdog"}}
            dungeon.finish_attempt(report, dungeon.directory, dungeon.names, "owner")
            dungeon.disconnect_party.assert_called_once_with(owner="owner")
            self.assertTrue(report["logout_confirmed"])
            self.assertFalse(report.get("parked_verified", False))
            self.assertEqual(report["error"]["message"], "watchdog")

    def test_changed_actor_ownership_prevents_party_logout_even_after_parking(self):
        with tempfile.TemporaryDirectory() as root:
            dungeon = Deadmines.__new__(Deadmines)
            dungeon.directory = Path(root)
            dungeon.names = list("abcde")
            dungeon.lua = Mock(side_effect=[True, True, False, True, True])
            dungeon.status = Mock(return_value={"characters": {}})
            dungeon.disconnect_party = Mock()
            report = {"cleanup_errors": [], "parked_verified": True}
            dungeon.finish_attempt(report, dungeon.directory, dungeon.names, "owner")
            dungeon.disconnect_party.assert_not_called()
            self.assertEqual(len(report["cleanup_errors"]), 1)


if __name__ == "__main__":
    unittest.main()
