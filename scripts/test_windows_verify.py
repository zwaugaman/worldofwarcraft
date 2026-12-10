"""Check that read-only verification rejects partial or incorrect lab state."""

import unittest
from datetime import datetime, timezone
import json
import io
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from windows_verify import collect, event_stream, executable_version, rpc, validate_character, validate_sessions


class VerificationTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Native Windows verification")
    def test_server_mode_verification_needs_no_sdk_viewer_or_event_files(self):
        import windows_lab as lab
        services = {name: {"port": lab.PORTS[name], "ready": True} for name in lab.expected_services("server")}
        with patch("windows_verify.lab.launch_mode", return_value="server"), \
             patch("windows_verify.lab.status_data", return_value={"mode": "server", "services": services}), \
             patch("windows_verify.lab.preflight_ports"), \
             patch("windows_verify.lab.clock_state", return_value={"speed": 2}), \
             patch("windows_verify.lab.headless_state", return_value={"owned_processes": 3, "visible_windows": []}), \
             patch("windows_verify.rpc", side_effect=AssertionError("Server mode contacted SDK")), \
             patch("windows_verify.urllib.request.urlopen", side_effect=AssertionError("Server mode contacted viewer")), \
             patch("windows_verify.event_stream", side_effect=AssertionError("Server mode read SDK events")):
            report = collect("verify")
        self.assertTrue(report["success"], report)
        self.assertEqual(report["mode"], "server")

    @unittest.skipUnless(os.name == "nt", "Native Windows verification")
    def test_visible_owned_window_fails_headless_verification(self):
        import windows_lab as lab
        services = {name: {"port": lab.PORTS[name], "ready": True} for name in lab.expected_services("server")}
        with patch("windows_verify.lab.launch_mode", return_value="server"), \
             patch("windows_verify.lab.status_data", return_value={"mode": "server", "services": services}), \
             patch("windows_verify.lab.preflight_ports"), \
             patch("windows_verify.lab.clock_state", return_value={"speed": 1}), \
             patch("windows_verify.lab.headless_state", return_value={"owned_processes": 3, "visible_windows": [{"pid": 123, "title": "Unexpected"}]}):
            report = collect("verify")
        self.assertFalse(report["success"])
        self.assertTrue(any(check["name"] == "headless processes" and not check["ok"] for check in report["checks"]))

    def test_rpc_uses_the_selected_instance_port(self):
        response = io.BytesIO(b'{"result": []}')
        with patch("windows_verify.PORTS", {"clients": 22444}), \
             patch("windows_verify.urllib.request.urlopen", return_value=response) as request:
            self.assertEqual(rpc("sessions.list"), [])
        self.assertEqual(request.call_args.args[0].full_url, "http://127.0.0.1:22444/rpc")

    def test_stream_needs_recent_records_and_tolerates_partial_append(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            event = {"t": datetime.now(timezone.utc).timestamp() * 1000, "type": "state"}
            path.write_text(json.dumps(event) + '\n{"t":', encoding="utf-8")
            self.assertEqual(event_stream(path)["last_type"], "state")
            event["t"] -= 60000
            probe = {"t": datetime.now(timezone.utc).timestamp() * 1000, "type": "api"}
            path.write_text(json.dumps(event) + "\n" + json.dumps(probe), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "stale"):
                event_stream(path)
            path.write_text(json.dumps(probe), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "No complete state"):
                event_stream(path)
            path.write_text("", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "No complete"):
                event_stream(path)

    def test_blocked_executable_is_not_reported_as_ready(self):
        with patch("windows_verify.subprocess.run", side_effect=OSError("Application Control blocked this file")):
            with self.assertRaisesRegex(OSError, "Application Control"):
                executable_version(Path("server/authserver.exe"))

    def test_sessions_require_both_expected_characters(self):
        good = [{"char": "Leeroywar", "status": "in_world"},
                {"char": "Leeroymage", "status": "in_world"}]
        self.assertEqual(validate_sessions(good), good)
        for sessions in ([], good[:1], good + [good[0]], good + [{"char": "Other", "status": "in_world"}],
                         [good[0], {"char": "Leeroymage", "status": "connecting"}]):
            with self.subTest(sessions=sessions), self.assertRaises(RuntimeError):
                validate_sessions(sessions)

    def test_character_requires_correct_identity_and_no_script_error(self):
        result = {"name": "Leeroywar", "guid": "0x1"}
        self.assertEqual(validate_character("Leeroywar", {"result": result}), result)
        for reply in ({}, {"result": {"name": "Other", "guid": "0x1"}},
                      {"result": result, "script_errors": {"count": 1}},
                      {"result": {"name": "Leeroywar"}}):
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                validate_character("Leeroywar", reply)

    def test_offline_verify_reports_failure_without_raising(self):
        with patch("windows_verify.socket.create_connection", side_effect=OSError("offline")), \
             patch("windows_verify.rpc", side_effect=OSError("offline")), \
             patch("windows_verify.urllib.request.urlopen", side_effect=OSError("offline")):
            report = collect("verify")
        self.assertFalse(report["success"])
        self.assertTrue(any(c.get("error") == "offline" for c in report["checks"]))


if __name__ == "__main__":
    unittest.main()
