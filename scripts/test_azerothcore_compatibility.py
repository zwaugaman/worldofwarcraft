"""The compatibility command must propagate failures and require real source inputs."""

import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import check_azerothcore_compatibility as check


def successful_tests():
    events = [{"Action": "pass", "Package": check.CLIENT_PACKAGE, "Test": name} for name in check.REQUIRED_CONTRACTS]
    events += [{"Action": "pass", "Package": check.SESSION_PACKAGE, "Test": "TestSessionFixture"}]
    events += [{"Action": "pass", "Package": package} for package in (check.CLIENT_PACKAGE, check.SESSION_PACKAGE)]
    return "\n".join(json.dumps(event) for event in events)


class CompatibilityCommandTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="compatibility check ")
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "source"
        self.output = Path(temporary.name) / "report"
        self.root = Path(temporary.name) / "repo"
        self.sdk_source = self.root / "azsdk/client/protocol.go"
        self.sdk_source.parent.mkdir(parents=True)
        self.sdk_source.write_text("package client\n", encoding="utf-8")
        (self.root / "azsdk/go.mod").write_text("module fixture\n", encoding="utf-8")
        root = patch.object(check, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        for name in check.HEADERS:
            header = self.source / name
            header.parent.mkdir(parents=True, exist_ok=True)
            header.write_text("fixture header", encoding="utf-8")

    def invoke(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return check.main(["--source", str(self.source), "--output", str(self.output), "--go", sys.executable])

    def report(self):
        return json.loads((self.output / "report.json").read_text(encoding="utf-8"))

    def test_missing_headers_fail_before_running_commands(self):
        (self.source / check.HEADERS[0]).unlink()
        with patch.object(check.subprocess, "run") as run:
            self.assertNotEqual(self.invoke(), 0)
        run.assert_not_called()
        self.assertEqual(self.report()["status"], "failed")
        self.assertIn(check.HEADERS[0], self.report()["error"])

    def test_failed_tests_stop_before_vet_and_build(self):
        def run(command, **kwargs):
            if command[0] == "git":
                return subprocess.CompletedProcess(command, 0, stdout="sdk-revision\n")
            if command[1] == "env":
                return subprocess.CompletedProcess(command, 0, stdout="windows\namd64\ngo1.27.4\n")
            return subprocess.CompletedProcess(command, 7, stdout="FAIL: protocol changed\n")

        with patch.object(check.subprocess, "run", side_effect=run) as commands:
            self.assertEqual(self.invoke(), 7)
        report = self.report()
        self.assertEqual(report["status"], "failed")
        self.assertEqual([step["name"] for step in report["checks"]], ["tests"])
        self.assertIn("protocol changed", (self.output / report["checks"][0]["log"]).read_text(encoding="utf-8"))
        test_call = next(call for call in commands.call_args_list if "test" in call.args[0])
        self.assertEqual(test_call.kwargs["env"]["LEEROY_AZEROTHCORE_SOURCE"], str(self.source.resolve()))
        self.assertEqual(test_call.kwargs["env"]["GOWORK"], "off")
        self.assertNotIn("-skip", test_call.args[0])

    def test_build_failure_cannot_report_a_pass(self):
        def run(command, **kwargs):
            if command[0] == "git":
                return subprocess.CompletedProcess(command, 0, stdout="sdk-revision\n")
            if command[1] == "env":
                return subprocess.CompletedProcess(command, 0, stdout="linux\namd64\ngo1.27.4\n")
            return subprocess.CompletedProcess(command, 2 if command[1] == "build" else 0,
                                               stdout=successful_tests() if command[1] == "test" else "")

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertEqual(self.invoke(), 2)
        self.assertEqual(self.report()["status"], "failed")
        self.assertEqual(len(self.report()["checks"]), 3)
        self.assertEqual(len(self.report()["header_sha256"]), len(check.HEADERS))

    def test_all_checks_pass_with_paths_containing_spaces(self):
        def run(command, **kwargs):
            text = "linux\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests() if command[1] == "test" else ""
            return subprocess.CompletedProcess(command, 0, stdout=text)

        with patch.object(check.subprocess, "run", side_effect=run), patch.dict(os.environ, GOOS="other"):
            self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.report()["status"], "passed")
        self.assertEqual([step["name"] for step in self.report()["checks"]], ["tests", "vet", "build"])

    def test_inherited_flags_cannot_filter_the_suites(self):
        def run(command, **kwargs):
            if command[0] == "git":
                return subprocess.CompletedProcess(command, 0, stdout="sdk-revision\n")
            self.assertEqual(kwargs["env"]["GOFLAGS"], "")
            text = "windows\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests() if command[1] == "test" else ""
            return subprocess.CompletedProcess(command, 0, stdout=text)

        with patch.object(check.subprocess, "run", side_effect=run), patch.dict(os.environ, GOFLAGS="-run=^$"):
            self.assertEqual(self.invoke(), 0)
        self.assertTrue(all(status == "pass" for status in self.report()["test_results"]["contracts"].values()))

    def test_success_without_contract_execution_is_rejected(self):
        def run(command, **kwargs):
            text = "linux\namd64\ngo1.27.4\n" if command[1] == "env" else ""
            return subprocess.CompletedProcess(command, 0, stdout=text)

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertNotEqual(self.invoke(), 0)
        self.assertEqual(self.report()["status"], "failed")
        self.assertIn("not run", self.report()["error"])
        self.assertEqual(len(self.report()["checks"]), 1)

    def test_skipped_contract_is_rejected(self):
        def run(command, **kwargs):
            text = "linux\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests()
            if command[1] == "test":
                text = text.replace('"Action": "pass", "Package": "' + check.CLIENT_PACKAGE + '", "Test": "' + check.REQUIRED_CONTRACTS[0],
                                    '"Action": "skip", "Package": "' + check.CLIENT_PACKAGE + '", "Test": "' + check.REQUIRED_CONTRACTS[0])
            return subprocess.CompletedProcess(command, 0, stdout=text)

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertNotEqual(self.invoke(), 0)
        self.assertIn(check.REQUIRED_CONTRACTS[0], self.report()["error"])

    def test_timeout_keeps_partial_output_and_fails(self):
        def run(command, **kwargs):
            if command[0] == "git":
                return subprocess.CompletedProcess(command, 0, stdout="sdk-revision\n")
            if command[1] == "env":
                return subprocess.CompletedProcess(command, 0, stdout="linux\namd64\ngo1.27.4\n")
            raise subprocess.TimeoutExpired(command, 600, output=b"partial test output")

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertEqual(self.invoke(), 124)
        self.assertEqual(self.report()["status"], "failed")
        self.assertEqual(self.report()["checks"][0]["exit_code"], 124)
        self.assertIn("partial test output", (self.output / self.report()["checks"][0]["log"]).read_text(encoding="utf-8"))

    def test_previous_run_logs_are_retained(self):
        def passed(command, **kwargs):
            output = "windows\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests() if command[1] == "test" else ""
            return subprocess.CompletedProcess(command, 0, stdout=output)

        with patch.object(check.subprocess, "run", side_effect=passed):
            self.assertEqual(self.invoke(), 0)
        first = self.report()
        first_log = self.output / first["checks"][0]["log"]
        original = first_log.read_text(encoding="utf-8")

        def failed(command, **kwargs):
            if command[1] == "env":
                return subprocess.CompletedProcess(command, 0, stdout="windows\namd64\ngo1.27.4\n")
            return subprocess.CompletedProcess(command, 9, stdout="FAIL: separate second run\n")

        with patch.object(check.subprocess, "run", side_effect=failed):
            self.assertEqual(self.invoke(), 9)
        self.assertEqual(first_log.read_text(encoding="utf-8"), original)
        self.assertNotEqual(first["run_id"], self.report()["run_id"])

    def test_changed_header_cannot_report_a_pass(self):
        def run(command, **kwargs):
            if command[1] == "test":
                (self.source / check.HEADERS[0]).write_text("header changed while testing", encoding="utf-8")
            output = "windows\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests() if command[1] == "test" else ""
            return subprocess.CompletedProcess(command, 0, stdout=output)

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertNotEqual(self.invoke(), 0)
        self.assertEqual(self.report()["status"], "failed")
        self.assertIn(check.HEADERS[0], str(self.report()["input_changes"]))

    def test_changed_sdk_source_cannot_report_a_pass(self):
        def run(command, **kwargs):
            if command[1] == "test":
                self.sdk_source.write_text("package client\n// changed during testing\n", encoding="utf-8")
            output = "windows\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests() if command[1] == "test" else ""
            return subprocess.CompletedProcess(command, 0, stdout=output)

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertNotEqual(self.invoke(), 0)
        self.assertIn("azsdk/client/protocol.go", self.report()["input_changes"])
        self.assertEqual(len(self.report()["checks"]), 1)

    def test_changed_external_controller_cannot_report_a_pass(self):
        controller = self.root / "scripts/deadmines_driver.lua"
        controller.parent.mkdir(parents=True)
        controller.write_text("return 1\n", encoding="utf-8")

        def run(command, **kwargs):
            if command[1] == "test":
                controller.write_text("return 2\n", encoding="utf-8")
            output = "windows\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests() if command[1] == "test" else ""
            return subprocess.CompletedProcess(command, 0, stdout=output)

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertNotEqual(self.invoke(), 0)
        self.assertIn("scripts/deadmines_driver.lua", self.report()["input_changes"])

    def test_source_fingerprint_and_run_report_are_self_contained(self):
        def run(command, **kwargs):
            output = "windows\namd64\ngo1.27.4\n" if command[1] == "env" else successful_tests() if command[1] == "test" else ""
            return subprocess.CompletedProcess(command, 0, stdout=output)

        with patch.object(check.subprocess, "run", side_effect=run):
            self.assertEqual(self.invoke(), 0)
        latest = self.report()
        self.assertEqual(len(latest["sdk_fingerprint"]), 64)
        self.assertIn("azsdk/client/protocol.go", latest["sdk_source_sha256"])
        saved = self.output / latest["run_report"]
        run_report = json.loads(saved.read_text(encoding="utf-8"))
        self.assertEqual(run_report["run_id"], latest["run_id"])
        self.assertEqual(run_report["sdk_fingerprint"], latest["sdk_fingerprint"])
        self.assertTrue((saved.parent / run_report["checks"][0]["log"]).is_file())
        self.assertFalse(list(self.output.rglob("*.tmp")))

    def test_overlapping_runs_keep_separate_reports(self):
        started, release = threading.Event(), threading.Event()
        role = threading.local()

        def run(command, **kwargs):
            if command[1] == "env":
                return subprocess.CompletedProcess(command, 0, stdout="windows\namd64\ngo1.27.4\n")
            if command[1] == "test":
                if role.slow:
                    started.set()
                    if not release.wait(5):
                        raise RuntimeError("test synchronization timed out")
                    return subprocess.CompletedProcess(command, 0, stdout=successful_tests())
                return subprocess.CompletedProcess(command, 8, stdout="FAIL: overlapping second run\n")
            return subprocess.CompletedProcess(command, 0, stdout="")

        def invoke(slow):
            role.slow = slow
            return self.invoke()

        with patch.object(check.subprocess, "run", side_effect=run), patch("builtins.print"), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(invoke, True)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(pool.submit(invoke, False).result(timeout=5), 8)
                second = self.report()
                self.assertEqual(second["status"], "failed")
                self.assertFalse(first.done())
            finally:
                release.set()
            self.assertEqual(first.result(timeout=5), 0)
        latest = self.report()
        self.assertEqual(latest["status"], "passed")
        self.assertNotEqual(latest["run_id"], second["run_id"])
        second_log = self.output / second["checks"][0]["log"]
        self.assertIn("overlapping second run", second_log.read_text(encoding="utf-8"))
        second_report = json.loads((self.output / second["run_report"]).read_text(encoding="utf-8"))
        self.assertEqual(second_report["status"], "failed")


if __name__ == "__main__":
    unittest.main()
