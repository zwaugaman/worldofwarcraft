"""Lifecycle ownership, bounded waits and machine-readable headless commands."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import windows_lab as lab


@unittest.skipUnless(os.name == "nt", "Native Windows lifecycle")
class LifecycleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        names = ("DEFAULT_LAB", "INSTANCES", "INSTANCE", "LAB", "SERVER", "BINARIES", "LOGS", "RECORD", "SIM_CLOCK", "PORTS")
        original = {name: getattr(lab, name) for name in names}
        self.addCleanup(lambda: [setattr(lab, name, value) for name, value in original.items()])
        lab.DEFAULT_LAB = Path(temporary.name)
        lab.INSTANCES = lab.DEFAULT_LAB / "instances"
        lab.BINARIES = lab.DEFAULT_LAB / "server"
        lab.select_instance("lifecycle", create=True)

    def test_operations_publish_stages_then_confirm_completion(self):
        with lab.managed_operation("start"):
            lab.lifecycle_stage("world")
            current = lab.lifecycle_data()
            self.assertEqual(current["phase"], "starting")
            self.assertEqual(current["stage"], "world")
            self.assertTrue(current["owner_alive"])
        finished = lab.lifecycle_data()
        self.assertEqual(finished["phase"], "running")
        self.assertEqual(finished["operation_id"], current["operation_id"])
        self.assertIsNone(lab._operation.get())

    def test_open_ports_do_not_claim_readiness_while_launcher_is_starting(self):
        lab.write_json(lab.LAB / "launch.json", {"version": 1, "mode": "server"})
        rec = {"mysql": {"pid": 1}, "auth": {"pid": 2}, "world": {"pid": 3}}
        snapshot = {lab.PORTS[name]: rec["world" if name == "soap" else name]["pid"] for name in lab.expected_services()}
        with lab.managed_operation("start"), patch.object(lab, "records", return_value=rec), \
             patch.object(lab, "owned", return_value=True):
            lab.lifecycle_stage("world")
            state = lab.status_data(include_sessions=False, listener_snapshot=snapshot)
            self.assertTrue(all(state["services"][name]["ready"] for name in lab.expected_services()))
            self.assertEqual(state["state"], "starting")

    def test_validation_rejection_preserves_previous_running_state(self):
        previous = {"version": 1, "phase": "running", "operation_id": "previous"}
        lab.write_json(lab.LAB / "lifecycle.json", previous)
        with self.assertRaisesRegex(ValueError, "rejected"):
            with lab.managed_operation("start"):
                raise ValueError("rejected before changes")
        self.assertEqual(lab.read_json(lab.LAB / "lifecycle.json"), previous)

    def test_partial_failure_keeps_the_stage_and_failure_for_the_next_process(self):
        with self.assertRaisesRegex(RuntimeError, "engine failed"):
            with lab.managed_operation("start"):
                lab.lifecycle_stage("client_readiness")
                raise RuntimeError("engine failed")
        current = lab.lifecycle_data()
        self.assertEqual(current["phase"], "failed")
        self.assertEqual(current["stage"], "client_readiness")
        self.assertEqual(current["error"], "engine failed")
        with self.assertRaisesRegex(RuntimeError, "failed at client_readiness"):
            lab.wait_for_ready(10)

    def test_keyboard_interrupt_is_recorded_without_quitting_a_world(self):
        with patch.object(lab, "terminate_owned") as terminate, self.assertRaises(KeyboardInterrupt):
            with lab.managed_operation("start"):
                lab.lifecycle_stage("world")
                raise KeyboardInterrupt()
        self.assertEqual(lab.lifecycle_data()["phase"], "interrupted")
        terminate.assert_not_called()

    def test_reused_launcher_pid_is_interrupted_even_when_its_path_matches(self):
        owner = {"pid": os.getpid(), **lab.process_identity(os.getpid())}
        owner["created"] -= 1
        lab.write_json(lab.LAB / "lifecycle.json", {"version": 1, "phase": "starting", "stage": "world", "owner": owner})
        self.assertEqual(lab.lifecycle_data()["phase"], "interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            lab.wait_for_ready(10)

    def test_library_start_and_stop_respect_the_same_operation_lock(self):
        with lab.file_lock(lab.LAB / ".operation.lock"), patch.object(lab, "_start") as start, \
             patch.object(lab, "_stop_locked") as stop:
            for operation in (lab.start, lab.stop):
                with self.assertRaisesRegex(RuntimeError, "Another launcher"):
                    operation()
        start.assert_not_called()
        stop.assert_not_called()

    def test_empty_lock_files_stay_exclusive_without_initializing_locked_bytes(self):
        path = lab.LAB / 'empty.lock'
        with lab.file_lock(path):
            self.assertEqual(path.stat().st_size, 0)
            with self.assertRaisesRegex(RuntimeError, 'Another launcher'):
                with lab.file_lock(path):
                    self.fail('Second handle acquired an owned lock')

    def test_first_time_lock_contention_serializes_all_writers(self):
        path = lab.LAB / 'contended.lock'
        count = 0
        def increment(_):
            nonlocal count
            with lab.file_lock(path, timeout=5):
                before = count
                time.sleep(0.001)
                count = before + 1
        with ThreadPoolExecutor(max_workers=8) as workers:
            list(workers.map(increment, range(24)))
        self.assertEqual(count, 24)
        self.assertEqual(path.stat().st_size, 0)

    def test_wait_rechecks_actual_clients_and_is_read_only(self):
        state = {"state": "running", "mode": "headless"}
        with patch.object(lab, "status_data", return_value=state), \
             patch.object(lab, "client_readiness", side_effect=[{"ready": False}, {"ready": True}]) as clients, \
             patch.object(lab.time, "sleep"):
            result = lab.wait_for_ready(1)
        self.assertTrue(result["readiness"]["clients"]["ready"])
        self.assertEqual(clients.call_count, 2)
        self.assertFalse((lab.LAB / "lifecycle.json").exists())

    def test_wait_on_a_stopped_world_times_out_without_creating_runtime_state(self):
        started = time.monotonic()
        with patch.object(lab, "status_data", return_value={"state": "stopped", "mode": "server"}):
            with self.assertRaisesRegex(TimeoutError, "within 0.03s"):
                lab.wait_for_ready(0.03)
        self.assertLess(time.monotonic() - started, 1)
        self.assertFalse((lab.LAB / "lifecycle.json").exists())

    def test_probe_timeout_uses_the_remaining_budget(self):
        with patch.object(lab.time, "monotonic", return_value=10):
            self.assertAlmostEqual(lab.probe_timeout(10.05), 0.05)
            self.assertEqual(lab.probe_timeout(100), 2)
            with self.assertRaises(TimeoutError):
                lab.probe_timeout(9)

    def test_json_error_does_not_mix_progress_with_the_result(self):
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()):
            result = lab.main(["status", "--instance", "missing", "--json"])
        value = json.loads(output.getvalue())
        self.assertEqual(result, 1)
        self.assertFalse(value["ok"])
        self.assertEqual(value["instance"], "missing")
        self.assertNotIn("status", value)

    def test_json_lock_rejection_does_not_replace_the_active_operation(self):
        with lab.managed_operation("start"):
            lab.lifecycle_stage("world")
            original_id = lab.lifecycle_data()["operation_id"]
            with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()):
                result = lab.main(["stop", "--instance", "lifecycle", "--json"])
            self.assertEqual(result, 1)
            self.assertIn("Another launcher", json.loads(output.getvalue())["error"])
            self.assertEqual(lab.lifecycle_data()["operation_id"], original_id)

    def test_json_cli_keeps_child_process_output_on_stderr(self):
        source = str(Path(lab.__file__).parent)
        program = """
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import windows_lab as lab
lab.DEFAULT_LAB=Path(sys.argv[2])
lab.INSTANCES=lab.DEFAULT_LAB/'instances'
def start(speed,mode=None):
    lab.lifecycle_stage('probe')
    print('python progress')
    lab.run([sys.executable,'-c',"print('child progress')"])
lab._start=start
lab.launch_mode=lambda:'server'
lab.status_data=lambda **kwargs:{'state':'running','instance':lab.INSTANCE,'mode':'server'}
sys.exit(lab.main(['start','--instance','json','--mode','server','--speed','2','--json']))
"""
        result = subprocess.run([sys.executable, "-c", program, source, str(lab.DEFAULT_LAB)],
                                capture_output=True, text=True, timeout=20, **lab.hidden_process_options())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])
        self.assertNotIn("progress", result.stdout)
        self.assertIn("python progress", result.stderr)
        self.assertIn("child progress", result.stderr)

    def test_viewer_readiness_requires_http_content_for_both_characters(self):
        for body, ready in ((b"still loading", False), (b"Leeroywar Leeroymage", True)):
            with patch.object(lab, "local_http", return_value=(200, body)):
                self.assertEqual(lab.viewer_readiness()["ready"], ready)


if __name__ == "__main__":
    unittest.main()
