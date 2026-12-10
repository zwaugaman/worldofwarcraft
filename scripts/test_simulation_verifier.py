"""The live speed verifier must never adopt a running world, even after a race."""
from contextlib import nullcontext, redirect_stderr
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import verify_simulation_speed as verify


class VerifierScopeTests(unittest.TestCase):
    def test_default_world_is_rejected_before_selection(self):
        with patch.object(sys, "argv", ["verify", "--instance", "default"]), \
             patch.object(verify.lab, "select_instance") as select, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                verify.main()
        select.assert_not_called()

    def test_running_probe_is_rejected_even_without_a_server_listener(self):
        state = {"services": {"world": {"owned": False, "listening": False}}, "processes": {"probe": {}}}
        with patch.object(sys, "argv", ["verify", "--instance", "test-speed"]), \
             patch.object(verify.lab, "select_instance"), \
             patch.object(verify.lab, "status_data", return_value=state), \
             patch.object(verify.lab, "owned", return_value=True), \
             patch.object(verify, "stop_world") as stop, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                verify.main()
        stop.assert_not_called()

    def test_world_started_before_lock_acquisition_is_never_adopted(self):
        stopped = {"services": {}, "processes": {}}
        running = {"services": {"world": {"owned": True, "listening": True}}, "processes": {}}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(sys, "argv", ["verify", "--instance", "test-speed", "--report", str(Path(temp) / "report.json")]), \
             patch.object(verify.lab, "select_instance"), \
             patch.object(verify.lab, "status_data", side_effect=[stopped, running]), \
             patch.object(verify.lab, "managed_operation", return_value=nullcontext()), \
             patch.object(verify.lab, "runtime_binary"), \
             patch.object(verify, "verify_rate") as run, \
             patch.object(verify, "stop_world") as stop, redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                verify.main()
        run.assert_not_called()
        stop.assert_not_called()

    def test_gameplay_failure_still_saves_stops_and_records_the_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "report.json"
            with patch.object(sys, "argv", ["verify", "--instance", "test-speed", "--report", str(report)]), \
                 patch.object(verify.lab, "select_instance"), \
                 patch.object(verify.lab, "status_data", return_value={"services": {}, "processes": {}}), \
                 patch.object(verify.lab, "managed_operation", return_value=nullcontext()), \
                 patch.object(verify.lab, "runtime_binary"), \
                 patch.object(verify, "verify_rate", side_effect=RuntimeError("probe failed")), \
                 patch.object(verify, "stop_world") as stop:
                with self.assertRaisesRegex(RuntimeError, "probe failed"):
                    verify.main()
            stop.assert_called_once()
            result = json.loads(report.read_text())
            self.assertFalse(result["success"])
            self.assertTrue(result["cleanup"])
            self.assertEqual(result["error"], "RuntimeError: probe failed")


if __name__ == "__main__":
    unittest.main()
