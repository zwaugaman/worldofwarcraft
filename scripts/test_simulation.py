"""Clock integration checks; compile server/simulation/clock_test.cpp first."""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import queue
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("windows_lab", ROOT / "scripts/windows_lab.py")
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


class LauncherTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        local = patch.multiple(lab, LAB=root, SERVER=root / "server", LOGS=root / "logs",
                               RECORD=root / "processes.json", SIM_CLOCK=root / "simulation/clock.state")
        local.start()
        self.addCleanup(local.stop)

    def test_speed_validation(self):
        for value in ("0.1", "0.5", "1", "2", "10"):
            self.assertEqual(lab.simulation_speed(value), float(value))
        for value in ("0", "-1", "0.01", "11", "nan", "inf", "fast"):
            with self.assertRaises(argparse.ArgumentTypeError):
                lab.simulation_speed(value)

    def test_running_world_cannot_change_speed(self):
        with patch.object(lab, "listening", return_value=True), \
             patch.object(lab, "clock_state", return_value={"speed": 1}), \
             patch.object(lab, "configure") as configure:
            with self.assertRaisesRegex(RuntimeError, "already running at 1x"):
                lab.start(2)
            configure.assert_not_called()

    def test_status_exposes_speed(self):
        with patch.object(lab, "clock_state", return_value={"speed": 0.5}), \
             patch.object(lab, "listening", return_value=False), \
             patch.object(lab, "records", return_value={}), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            lab.status()
        self.assertEqual(json.loads(out.getvalue())["simulation"]["speed"], 0.5)


class NativeClockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exe = Path(os.getenv("LEEROY_CLOCK_TEST_EXE", str(ROOT / "var/speed-tests/clock_test.exe")))
        if not cls.exe.exists():
            raise unittest.SkipTest("Compile server/simulation/clock_test.cpp and set LEEROY_CLOCK_TEST_EXE")

    def probe(self, speed, state):
        env = os.environ.copy()
        env["LEEROY_SIM_SPEED"] = str(speed)
        env["LEEROY_SIM_CLOCK"] = str(state)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.run([str(self.exe)], env=env, capture_output=True, text=True,
                              timeout=10, creationflags=flags)

    def test_slow_normal_and_fast_clocks(self):
        with tempfile.TemporaryDirectory() as temp:
            for speed in (0.1, 0.5, 1, 2, 10):
                with self.subTest(speed=speed):
                    result = self.probe(speed, Path(temp) / f"clock-{speed}")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    sample = json.loads(result.stdout)
                    self.assertAlmostEqual(sample["game"] / sample["real"], speed, delta=speed * 0.02)
                    self.assertAlmostEqual(sample["steady"] / sample["real"], speed, delta=speed * 0.02)

    def test_saved_epoch_survives_return_to_normal_speed(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "clock"
            result = self.probe(10, state)
            self.assertEqual(result.returncode, 0, result.stderr)
            before = state.read_text().split()
            offset_before = int(before[3]) - int(before[2])
            self.assertGreater(offset_before, 500_000_000)
            result = self.probe(1, state)
            self.assertEqual(result.returncode, 0, result.stderr)
            after = state.read_text().split()
            offset_after = int(after[3]) - int(after[2])
            self.assertAlmostEqual(offset_before, offset_after, delta=1_000_000)

    def test_invalid_speed_and_damaged_state_fail_before_running(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "clock"
            for speed in (0, -1, "nan", 11):
                result = self.probe(speed, state)
                self.assertEqual(result.returncode, 2)
                self.assertIn("LEEROY_SIM_SPEED", result.stderr)
                self.assertFalse(state.exists())
            state.write_text("damaged clock")
            result = self.probe(2, state)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(state.read_text(), "damaged clock")

    def test_overflowing_timestamp_does_not_destroy_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "clock"
            for contents in ("LEEROY_SIM_CLOCK_V1 1 1 9223372036854775807\n",
                             "LEEROY_SIM_CLOCK_V1 1 9223372036854775807 1\n"):
                state.write_text(contents)
                result = self.probe(1, state)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertEqual(state.read_text(), contents)

    @unittest.skipUnless(os.name == "nt", "Windows file-sharing regression")
    def test_brief_reader_lock_does_not_interrupt_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "clock"
            initial = self.probe(1, state)
            self.assertEqual(initial.returncode, 0, initial.stderr)
            env = {**os.environ, "LEEROY_SIM_SPEED": "1", "LEEROY_SIM_CLOCK": str(state)}
            with state.open("rb"):
                process = subprocess.Popen([str(self.exe)], env=env, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
                time.sleep(0.25)
            output, error = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, error)
            self.assertEqual(json.loads(output)["speed"], 1)

    def test_checkpoint_wall_anchor_uses_current_wall_time(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "clock"
            env = {**os.environ, "LEEROY_SIM_SPEED": "2", "LEEROY_SIM_CLOCK": str(state)}
            result = subprocess.run([str(self.exe), "--skew-origin"], env=env, capture_output=True,
                                    text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(result.returncode, 0, result.stderr)
            wall = int(state.read_text().split()[2])
            self.assertLess(abs(time.time_ns() - wall), 1_000_000_000)

    @unittest.skipUnless(os.name == "nt", "Windows file-sharing regression")
    def test_reader_lock_does_not_stall_update_frames(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "clock"
            env = {**os.environ, "LEEROY_SIM_SPEED": "2", "LEEROY_SIM_CLOCK": str(state)}
            process = subprocess.Popen([str(self.exe), "--runtime-lock"], env=env,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, creationflags=subprocess.CREATE_NO_WINDOW)
            lines = queue.Queue()

            def read_output():
                try:
                    for line in process.stdout:
                        lines.put(line)
                finally:
                    lines.put(None)

            reader = threading.Thread(target=read_output, daemon=True)
            reader.start()

            def receive(stage):
                try:
                    line = lines.get(timeout=10)
                except queue.Empty:
                    self.fail(f"Native clock probe did not acknowledge {stage} while reader was held")
                self.assertIsNotNone(line, f"Native clock probe exited before {stage}")
                return json.loads(line)

            try:
                self.assertEqual(receive("ready"), {"ready": True})
                previous = state.read_bytes()
                with state.open("rb") as locked:
                    process.stdin.write("\n")
                    process.stdin.flush()
                    # Require completed updates before releasing the reader,
                    # without assuming a minimum host frame rate.
                    progress = receive("updates under the reader lock")
                    self.assertEqual(progress, {"frames": 32, "checkpoint_pending": True})
                    self.assertEqual(locked.read(), previous)
                process.stdin.write("\n")
                process.stdin.flush()
                self.assertEqual(receive("final save"), {"saved": True})
                process.wait(timeout=5)
                reader.join(timeout=5)
                self.assertFalse(reader.is_alive(), "Native clock output reader did not finish")
                error = process.stderr.read()
                self.assertEqual(process.returncode, 0, error)
                saved = state.read_text().split()
                self.assertEqual(len(saved), 4)
                self.assertEqual(saved[:2], ["LEEROY_SIM_CLOCK_V1", "2"])
                self.assertGreater(int(saved[2]), 0)
                self.assertGreater(int(saved[3]), 0)
                self.assertNotEqual(state.read_bytes(), previous)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
                reader.join(timeout=5)
                process.stdin.close()
                process.stdout.close()
                process.stderr.close()

    @unittest.skipUnless(os.name == "nt", "Windows file-sharing regression")
    def test_persistent_lock_fails_with_previous_checkpoint_intact(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "clock"
            self.assertEqual(self.probe(1, state).returncode, 0)
            previous = state.read_bytes()
            with state.open("rb"):
                start = time.monotonic()
                result = self.probe(2, state)
                elapsed = time.monotonic() - start
            self.assertEqual(result.returncode, 2)
            self.assertIn("bounded retries", result.stderr)
            self.assertLess(elapsed, 4)
            self.assertEqual(state.read_bytes(), previous)


if __name__ == "__main__":
    unittest.main()
