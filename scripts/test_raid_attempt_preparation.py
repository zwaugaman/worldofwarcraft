"""Pre-pull failures must retain a report without dispatching combat."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from raid_tactics import run_attempt


class AttemptPreparationTests(unittest.TestCase):
    def raid(self, root):
        return SimpleNamespace(name="sandbox",path=Path(root),cleanup_needed=False,
            end=None,metrics={},cleanup_errors=[],timing={},navigation={},
            prepare=Mock(),go=Mock(),snapshot=Mock())

    def test_preparation_failure_is_reported_before_any_pull(self):
        for error in (RuntimeError("required buff refused"),KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__),tempfile.TemporaryDirectory() as root:
                raid=self.raid(root)
                with patch("raid_tactics.prepare",side_effect=error),patch("raid_tactics.finish_raid") as finish:
                    report=run_attempt(raid,600,Path(root))
                raid.prepare.assert_not_called()
                raid.go.assert_not_called()
                finish.assert_called_once_with(raid)
                self.assertEqual(report["failure_stage"],"preparation")
                self.assertEqual(report["error_type"],type(error).__name__)
                self.assertFalse(report["preparation_completed"])
                self.assertFalse(report["combat_started"])
                self.assertNotIn("event_window",report)
                self.assertEqual(json.loads((Path(root)/"report.json").read_text())["failure_stage"],"preparation")

    def test_invalid_reused_fixture_is_a_reported_preparation_failure(self):
        with tempfile.TemporaryDirectory() as root:
            raid=self.raid(root)
            with patch("raid_tactics.build_preflight",return_value={"Tank":{
                    "talents":{"points":1},"alive":True,"combat":False}}),patch("raid_tactics.finish_raid"):
                report=run_attempt(raid,600,Path(root),prepared=True)
            self.assertEqual(report["failure_stage"],"preparation")
            raid.prepare.assert_not_called()
            raid.go.assert_not_called()

    def test_readiness_failure_stays_distinct_from_preparation(self):
        with tempfile.TemporaryDirectory() as root:
            raid=self.raid(root)
            with patch("raid_tactics.prepare"),patch("raid_tactics.finish_raid"):
                report=run_attempt(raid,600,Path(root),readiness=lambda _:({"passed":False},{}))
            self.assertTrue(report["preparation_completed"])
            self.assertEqual(report["failure_stage"],"readiness")
            self.assertFalse(report["combat_started"])
            raid.go.assert_not_called()


if __name__=="__main__":
    unittest.main()
