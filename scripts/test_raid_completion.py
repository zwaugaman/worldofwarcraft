"""Archive evidence and runner ending checks; no native game sessions."""

import contextlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from raid_tactics import encounter_kill, main, run_attempt, publish_attempt_report


def kill(t, **extra):
    return {"seq": 7, "type": "party_kill", "t": t,
            "data": {"victim": {"entry": 15956}}, **extra}


class EncounterEvidenceTests(unittest.TestCase):
    def test_invalid_records_do_not_hide_a_later_native_kill(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "tank.events.jsonl"
            records = [[], {"type": "state", "data": [1, 2]},
                       {"type": "kill", "data": [1]},
                       {"type": "kill", "data": {"victim": "unloaded"}},
                       kill("not a timestamp"), kill(float("nan")), kill(True),
                       kill(999), kill(2001), kill(1500)]
            path.write_text("partial line\n" + "\n".join(json.dumps(e) for e in records), encoding="utf-8")
            result = encounter_kill(Path(root), 1000, 2000)
            self.assertEqual(result["event"]["t"], 1500)

    def test_only_kill_records_within_the_wall_window_count(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "tank.events.jsonl"
            records = [kill(999), kill(2001), kill(1500, type="damage")]
            path.write_text("\n".join(json.dumps(e) for e in records), encoding="utf-8")
            self.assertIsNone(encounter_kill(Path(root), 1000, 2000))

    def test_invalid_window_is_rejected_instead_of_guessing(self):
        with tempfile.TemporaryDirectory() as root:
            for begin, end in ((2000, 1000), (float("nan"), 2000), (True, 2000)):
                with self.subTest(begin=begin, end=end), self.assertRaises(ValueError):
                    encounter_kill(Path(root), begin, end)


class RunnerEndingTests(unittest.TestCase):
    def test_locked_primary_uses_complete_fallback_and_keeps_writing_it(self):
        from windows_lab import write_json
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root);primary=directory/"report.json"
            primary.write_text('{"stale":true}')
            report={"samples":[{"alive":10}]}
            def save(path,value):
                if path==primary:raise PermissionError("reader denies delete sharing")
                write_json(path,value)
            with patch("raid_tactics.lab.write_json",side_effect=save):
                path=publish_attempt_report(directory,report)
                report['restored']={"restored":True}
                self.assertEqual(publish_attempt_report(directory,report),path)
            self.assertTrue(json.loads(primary.read_text())['stale'])
            saved=json.loads(path.read_text())
            self.assertTrue(saved['restored']['restored'])
            self.assertEqual(saved['samples'],[{"alive":10}])
            self.assertNotIn('error',report)

    def test_report_contention_does_not_end_combat_or_skip_kill_evidence(self):
        from windows_lab import write_json
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root);events=directory/'events';events.mkdir()
            (events/'tank.events.jsonl').write_text(json.dumps(kill(15000)))
            raid=self.raid(root);raid.window_complete.side_effect=[False,True]
            def save(path,value):
                if path==directory/'report.json':raise PermissionError('report locked')
                write_json(path,value)
            with patch('raid_tactics.prepare'),patch('raid_tactics.time.time',return_value=10.0), \
                    patch('raid_tactics.time.sleep'),patch('raid_tactics.lab.write_json',side_effect=save):
                report=run_attempt(raid,90,directory)
            self.assertEqual(raid.snapshot.call_count,2)
            self.assertTrue(raid.done and report['kill_confirmed'])
            self.assertNotIn('error',report)
            self.assertTrue(Path(report['report_publication']['path']).exists())

    def raid(self, root, speed=1):
        # Shared clock anchored at wall/game 1000 ms; the run starts at wall
        # 10000 ms. At normal speed the two domains happen to match.
        game_start = 1000 + (10000 - 1000) * speed
        sample = {"wall_time": 20.0, "actors": {"Tank": {"now_ms": game_start + 10000 * speed}}}
        raid = SimpleNamespace(name="sandbox", path=Path(root), cleanup_needed=True, done=False, navigation={},
                               end=None, metrics={}, cleanup_errors=[], timing={})
        raid.prepare = Mock(return_value={"actors": {}})

        def go():
            raid.start_ms = game_start

        def finish(value=None):
            raid.end = value or sample
            raid.done = True

        raid.go = Mock(side_effect=go)
        raid.snapshot = Mock(return_value=sample)
        raid.window_complete = Mock(return_value=True)
        raid.finish = Mock(side_effect=finish)
        return raid

    def test_archive_window_uses_wall_time_at_every_simulation_speed(self):
        for speed in (.1, 1, 2, 10):
            with self.subTest(speed=speed), tempfile.TemporaryDirectory() as root:
                directory = Path(root)
                events = directory / "events"
                events.mkdir()
                (events / "tank.events.jsonl").write_text(json.dumps(kill(15000)), encoding="utf-8")
                raid = self.raid(root, speed)
                with patch("raid_tactics.prepare"), patch("raid_tactics.time.time", return_value=10.0):
                    report = run_attempt(raid, 90, directory)
                self.assertTrue(report["kill_confirmed"])
                self.assertEqual(report["event_window"]["clock"], "unix_wall_ms")
                self.assertEqual(report["event_window"]["start_ms"], 10000)
                self.assertEqual(report["event_window"]["end_ms"], 20000)
                self.assertTrue(raid.done)

    def test_evidence_read_failure_returns_report_after_cleanup(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            raid = self.raid(root)
            with patch("raid_tactics.prepare"), patch("raid_tactics.time.time", return_value=10.0), \
                    patch("raid_tactics.encounter_kill", side_effect=PermissionError("event file locked")):
                report = run_attempt(raid, 90, directory)
            self.assertTrue(raid.done)
            self.assertFalse(report["kill_confirmed"])
            self.assertEqual(report["kill_evidence_error"]["type"], "PermissionError")
            self.assertIn("error", report)
            self.assertTrue((directory / "report.json").is_file())

    def test_evidence_read_failure_does_not_replace_combat_failure(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            raid = self.raid(root)
            raid.snapshot.side_effect = RuntimeError("snapshot failed")
            with patch("raid_tactics.prepare"), patch("raid_tactics.time.time", return_value=10.0), \
                    patch("raid_tactics.encounter_kill", side_effect=OSError("event file unavailable")):
                report = run_attempt(raid, 90, directory)
            self.assertTrue(raid.done)
            self.assertEqual(report["error"], "snapshot failed")
            self.assertEqual(report["error_type"], "RuntimeError")
            self.assertIn("kill_evidence_error", report)

    def test_failed_final_report_write_still_returns_for_restoration(self):
        with tempfile.TemporaryDirectory() as root:
            raid = self.raid(root)
            with patch("raid_tactics.prepare"), patch("raid_tactics.time.time", return_value=10.0), \
                    patch("raid_tactics.lab.write_json", side_effect=[None, OSError("disk unavailable")]):
                report = run_attempt(raid, 90, Path(root))
            self.assertTrue(raid.done)
            self.assertEqual(report["report_write_error"]["message"], "disk unavailable")

    def test_administrative_cleanup_does_not_expand_kill_window(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            events = directory / "events"
            events.mkdir()
            (events / "tank.events.jsonl").write_text(json.dumps(kill(25000)), encoding="utf-8")
            raid = self.raid(root)
            with patch("raid_tactics.prepare"), patch("raid_tactics.time.time", side_effect=[10.0, 40.0]):
                report = run_attempt(raid, 90, directory)
            self.assertEqual(report["event_window"]["end_ms"], 20000)
            self.assertFalse(report["kill_confirmed"])

    def test_main_still_restores_when_final_evidence_and_report_write_fail(self):
        with tempfile.TemporaryDirectory() as root:
            raid = self.raid(root)
            recover = Mock(return_value={"restored": True})
            from windows_lab import write_json
            writes = []

            def save(path, value):
                writes.append(path)
                # prepared.json, progress report, then final attempt report.
                if len(writes) == 3:
                    raise OSError("final report write failed")
                write_json(path, value)

            with patch("sys.argv", ["raid_tactics.py", "run", "--prepared"]), \
                    patch("raid_tactics.lab.LAB", Path(root)), \
                    patch("raid_tactics.lab.select_instance"), \
                    patch("raid_tactics.lab.file_lock", return_value=contextlib.nullcontext()), \
                    patch("raid_tactics.TacticalRaid", return_value=raid), \
                    patch("raid_tactics.build_preflight", return_value={"Tank": {
                        "talents": {"points": 0}, "alive": True, "combat": False}}), \
                    patch("raid_tactics.time.time", return_value=10.0), \
                    patch("raid_tactics.encounter_kill", side_effect=PermissionError("event file locked")), \
                    patch("raid_tactics.lab.write_json", side_effect=save), \
                    patch("raid_tactics.recover_raid", recover), patch("sys.stdout"), patch("sys.stderr"):
                with self.assertRaisesRegex(RuntimeError, "^Tactical attempt failed:") as failure:
                    main()
            recover.assert_called_once()
            self.assertIs(recover.call_args.args[0], raid)
            reports = list(Path(root).glob("raid-attempts/*/report.json"))
            self.assertEqual(len(reports), 1)
            saved = json.loads(reports[0].read_text())
            self.assertTrue(saved["restored"]["restored"])
            self.assertIn(saved["error"],str(failure.exception))
            self.assertNotIn("cleanup/restoration",str(failure.exception))
            self.assertFalse(saved["raid_won"])
            self.assertEqual(saved["report_write_error"]["message"], "final report write failed")


if __name__ == "__main__":
    unittest.main()
