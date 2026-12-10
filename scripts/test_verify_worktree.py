"""Evidence must survive concurrent source edits without claiming newer code passed."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import verify_worktree as verify


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="Verification hé ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "repo"
        self.root.mkdir()
        initialized = subprocess.run(["git", "init", "--quiet", str(self.root)],
                                     env=os.environ.copy(), capture_output=True, **verify.hidden())
        self.assertEqual(initialized.returncode, 0, initialized.stderr.decode(errors="replace"))
        (self.root / ".gitignore").write_text("var/\ndata/\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_dirty_deleted_and_untracked_inputs_are_observed_without_copying_secrets(self):
        tracked = self.write("tracked.go", "before")
        self.write(".env", "secret")
        subprocess.run(["git", "add", "tracked.go", ".env"], cwd=self.root, check=True,
                       env=os.environ.copy(), capture_output=True, **verify.hidden())
        tracked.unlink()
        self.write("scripts/new.py", "untracked")
        self.write("var/local/processes.json", "private runtime")
        self.write("data/dbc/Spell.dbc", "fixture")
        inputs = verify.fingerprint(self.root)
        self.assertIsNone(inputs["tracked.go"])
        self.assertIn("scripts/new.py", inputs)
        self.assertIn("data/dbc/Spell.dbc", inputs)
        self.assertNotIn(".env", inputs)
        self.assertNotIn("var/local/processes.json", inputs)

    def test_a_later_edit_does_not_change_the_tested_copy_and_makes_evidence_stale(self):
        script = self.write("value.py", "print('original')")
        snapshot = Path(self.temp.name) / "source"
        captured = verify.fingerprint(self.root, destination=snapshot)
        script.write_text("print('edited')")
        result = subprocess.run([sys.executable, str(snapshot / "value.py")], capture_output=True,
                                text=True, check=True, **verify.hidden())
        self.assertEqual(result.stdout.strip(), "original")
        directory = Path(self.temp.name) / "evidence"
        directory.mkdir()
        report_path = directory / "report.json"
        verify.write_report(directory / "inputs.json", captured)
        verify.write_report(report_path, {"run_id": "one", "status": "passed", "success": True,
                                         "report": str(report_path), "checks": []})
        result = verify.status(self.root, report_path)
        self.assertFalse(result["applies_to_current_inputs"])
        self.assertEqual(result["current_changes"], ["value.py"])

    def test_additions_and_deletions_after_a_pass_are_also_stale(self):
        self.write("one.go", "one")
        before = verify.fingerprint(self.root)
        self.write("two.go", "two")
        (self.root / "one.go").unlink()
        self.assertEqual(verify.changes(before, verify.fingerprint(self.root)), ["one.go", "two.go"])

    def test_zero_tests_and_partial_logs_cannot_pass(self):
        self.assertFalse(verify.python_results("Ran 0 tests in 0.000s\n\nOK\n")["complete"])
        self.assertFalse(verify.python_results("Ran 4 tests in 1.001s\n\nFAILED (failures=1)\n")["complete"])
        failed = verify.python_results("FAIL: test_one (example.Tests.test_one)\n\nRan 4 tests in 1.001s\n\nFAILED (failures=1)\n")
        self.assertEqual(failed["run"], 4)
        self.assertEqual(failed["failed_tests"], ["test_one (example.Tests.test_one)"])
        self.assertFalse(verify.go_results('{"Package":"sdk","Action":"pass","Test":"TestOne"}')["complete"])
        self.assertFalse(verify.go_results('{"Package":"sdk","Action":"pass"}')["complete"])

    def test_skips_and_failures_are_preserved_instead_of_reported_as_passes(self):
        self.assertEqual(verify.python_results("Ran 8 tests in 0.111s\n\nOK (skipped=2)\n"),
                         {"complete": True, "run": 8, "skipped": 2, "failed_tests": []})
        events = [{"Package": "sdk", "Action": "pass", "Test": "TestOne"},
                  {"Package": "sdk", "Action": "skip", "Test": "TestData"},
                  {"Package": "sdk", "Action": "fail", "Test": "TestBroken/subcase"},
                  {"Package": "sdk", "Action": "fail"}]
        result = verify.go_results("\n".join(json.dumps(event) for event in events))
        self.assertFalse(result["complete"])
        self.assertEqual(result["skipped_tests"], ["sdk:TestData"])
        self.assertEqual(result["failed_tests"], ["sdk:TestBroken/subcase"])

    def test_environment_does_not_inherit_filters_or_live_test_opt_ins(self):
        snapshot = Path(self.temp.name) / "source"
        snapshot.mkdir()
        with patch.object(os, "environ", os.environ | {"GOFLAGS": "-run=^$", "GOOS": "linux", "GOWORK": "off",
                                     "WOWBENCH_LIVE_KIT": "another-owner", "LEEROY_AUTH_TEST_ADDR": "live",
                                     "AZVIEW_ACCEPTANCE_ADDR": "127.0.0.1:8800"}):
            env = verify.environment_for(snapshot, str(Path(self.temp.name) / "go.exe"))
        self.assertEqual(env["GOFLAGS"], "-mod=readonly")
        self.assertEqual(env["GOWORK"], str(snapshot / "go.work"))
        self.assertNotIn("GOOS", env)
        self.assertNotIn("WOWBENCH_LIVE_KIT", env)
        self.assertNotIn("LEEROY_AUTH_TEST_ADDR", env)
        self.assertNotIn("AZVIEW_ACCEPTANCE_ADDR", env)

    def test_timeout_retains_partial_output_and_cannot_be_green(self):
        output = Path(self.temp.name)
        result = verify.run_check("timeout", [sys.executable, "-u", "-c",
                                  "import time; print('partial',flush=True); time.sleep(20)"],
                                  self.root, os.environ.copy(), output, 0.5, verify.python_results)
        self.assertFalse(result["ok"])
        self.assertIn("error", result)
        self.assertIn("partial", Path(result["log"]).read_text())

    @unittest.skipUnless(os.name == "nt", "Native verification lock")
    def test_capture_race_is_inconclusive_before_running_any_checks(self):
        output = Path(self.temp.name) / "output"
        with patch.object(verify, "fingerprint", side_effect=[{"one": "a"}, {"one": "b"}, {"one": "b"}]), \
             patch.object(verify, "run_check") as run:
            report = verify.audit(self.root, output)
        self.assertFalse(report["success"])
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(report["capture_changes"], ["one"])
        run.assert_not_called()
        self.assertEqual(json.loads((output / "latest.json").read_text())["run_id"], report["run_id"])


if __name__ == "__main__":
    unittest.main()
