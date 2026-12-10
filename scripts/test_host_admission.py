"""No memory admission or shared slot; normal owned cleanup still works."""
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import host_admission as runner


@unittest.skipUnless(os.name == "nt", "Windows owned process jobs")
class CommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="leeroy-command-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def run_command(self, code, **kwargs):
        return runner.run_admitted([sys.executable, "-c", code], state_dir=self.root, run_timeout=10, **kwargs)

    def assert_clean(self, result):
        self.assertTrue(result["cleanup_confirmed"], result)
        self.assertEqual(result["cleanup_errors"], [], result)
        self.assertEqual(result["report_errors"], [], result)

    def test_memory_probes_policy_and_stale_owner_do_not_gate_command(self):
        (self.root / "owner.json").write_text("not an admission record")
        sample = mock.Mock(side_effect=AssertionError("RAM is not queried"))
        result = self.run_command("print('runs directly')", policy=object(), sampler=sample, wait=0)
        self.assertEqual(result["state"], "completed", result)
        sample.assert_not_called()
        self.assertIsNone(result["job_name"])
        self.assertEqual((self.root / "owner.json").read_text(), "not an admission record")
        self.assert_clean(result)

    def test_same_log_directory_allows_overlapping_commands(self):
        release = self.root / "release"
        markers = [self.root / "first", self.root / "second"]
        def command(marker):
            code = ("from pathlib import Path;import time;Path("+repr(str(marker))+").touch()\n"
                    "while not Path("+repr(str(release))+").exists():time.sleep(.02)")
            return self.run_command(code)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(command, marker) for marker in markers]
            try:
                deadline = time.monotonic()+8
                while not all(marker.exists() for marker in markers) and time.monotonic()<deadline:
                    time.sleep(.02)
                self.assertTrue(all(marker.exists() for marker in markers), "independent commands were serialized")
            finally:
                release.touch()
            results = [future.result(timeout=15) for future in futures]
        self.assertNotEqual(results[0]["run_id"], results[1]["run_id"])
        for result in results:
            self.assertEqual(result["state"], "completed", result)
            self.assert_clean(result)

    def test_failed_child_exit_is_preserved(self):
        result = self.run_command("raise SystemExit(7)")
        self.assertEqual((result["state"], result["exit_code"]), ("job_failed", 7))
        self.assert_clean(result)

    def test_timeout_only_stops_new_owned_tree(self):
        other = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"],
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            result = runner.run_command([sys.executable, "-c", "import time;time.sleep(30)"],
                                        state_dir=self.root, run_timeout=.3)
            self.assertEqual(result["state"], "timed_out", result)
            self.assertIsNone(other.poll(), "an unrelated process was stopped")
            self.assert_clean(result)
        finally:
            other.kill()
            other.wait(timeout=5)

    def test_pre_cancel_starts_no_command(self):
        result = self.run_command("raise AssertionError('must not start')", cancel=lambda: True)
        self.assertEqual(result["state"], "cancelled")
        self.assertFalse(result["job_started"])
        self.assert_clean(result)

    def test_running_cancellation_drains_owned_job(self):
        stop = threading.Event()
        timer = threading.Timer(.3, stop.set)
        timer.start()
        try:
            result = self.run_command("import time;time.sleep(30)", cancel=stop.is_set)
        finally:
            timer.cancel()
            timer.join()
        self.assertEqual(result["state"], "cancelled", result)
        self.assert_clean(result)

    def test_legacy_memory_flags_are_ignored_by_cli(self):
        module = Path(runner.__file__).resolve()
        result = subprocess.run([sys.executable, str(module), "--state-dir", str(self.root),
            "--min-free-mib", "999999999", "--reserve-mib", "999999999", "--max-commit-percent", "0",
            "--wait", "0", "--run-timeout", "10", "--", sys.executable, "-c", "print('no reservation')"],
            capture_output=True, text=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["state"], "completed")


if __name__ == "__main__":
    unittest.main()
