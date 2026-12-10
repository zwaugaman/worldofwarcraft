"""Adverse I/O deadlines, immutable termination targets and corrupt metadata."""
from contextlib import contextmanager, redirect_stdout, redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import windows_lab as lab


@contextmanager
def slow_server(part, protocol="HTTP/1.0"):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = protocol

        def do_GET(self):
            try:
                if part == "headers":
                    # Keep every socket read active without completing a header.
                    self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
                    self.wfile.flush()
                    for _ in range(100):
                        self.wfile.write(b"x")
                        self.wfile.flush()
                        time.sleep(0.02)
                else:
                    body = b"r" * 150000 if part == "complete" else b'{"result": ["Leeroywar", "Leeroymage"]}'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if part == "complete":
                        self.wfile.write(body)
                        return
                    for byte in body:
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                        time.sleep(0.02)
            except OSError:
                pass

        def do_POST(self):
            self.do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


@unittest.skipUnless(os.name == "nt", "Native Windows ownership")
class DeadlineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        keys = ("DEFAULT_LAB", "INSTANCES", "INSTANCE", "LAB", "SERVER", "BINARIES", "LOGS", "RECORD", "SIM_CLOCK", "PORTS")
        original = {key: getattr(lab, key) for key in keys}
        self.addCleanup(lambda: [setattr(lab, key, value) for key, value in original.items()])
        lab.DEFAULT_LAB = Path(temporary.name)
        lab.INSTANCES = lab.DEFAULT_LAB / "instances"
        lab.BINARIES = lab.DEFAULT_LAB / "server"
        lab.select_instance("deadlines", create=True)

    def record(self, pid=100, created=10):
        return {"pid": pid, "exe": str(Path(sys.executable).resolve()), "created": created}

    def test_record_replacement_cannot_redirect_a_termination(self):
        captured = self.record(100, 10)
        replacement = self.record(200, 20)
        foreign = self.record(100, 30)
        kernel = Mock()
        def identity(pid, **kwargs):
            value = foreign if pid == 100 else replacement
            return {key: value[key] for key in ("exe", "created")}
        with patch.object(lab, "records", side_effect=[{"worker": captured}, {"worker": replacement}]) as records, \
             patch.object(lab, "process_identity", side_effect=identity), \
             patch.object(lab.ctypes, "WinDLL", return_value=kernel):
            lab.terminate_owned("worker")
        self.assertEqual(records.call_count, 1)
        kernel.OpenProcess.assert_not_called()
        kernel.TerminateProcess.assert_not_called()

    def test_final_identity_validation_uses_the_exact_termination_handle(self):
        captured = self.record()
        original = {key: captured[key] for key in ("exe", "created")}
        kernel = Mock()
        kernel.OpenProcess.return_value = 12345
        with patch.object(lab, "records", return_value={"worker": captured}), \
             patch.object(lab, "process_identity", side_effect=[original, {**original, "created": 11}]) as identity, \
             patch.object(lab.ctypes, "WinDLL", return_value=kernel):
            lab.terminate_owned("worker")
        self.assertEqual(identity.call_args.kwargs["handle"], 12345)
        kernel.TerminateProcess.assert_not_called()
        kernel.CloseHandle.assert_called_once_with(12345)

    def test_file_sharing_retries_respect_the_outer_deadline(self):
        started = time.monotonic()
        with patch.object(Path, "read_bytes", side_effect=PermissionError("shared")):
            with self.assertRaises(TimeoutError), lab.deadline_scope(started + 0.04):
                lab.read_json(lab.LAB / "locked.json")
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertIsNone(lab._deadline.get())

    def test_json_timeout_does_not_restart_status_io_after_expiry(self):
        def blocked(**kwargs):
            return lab.read_json(lab.LAB / "blocked.json")
        read_bytes = Path.read_bytes
        def read(path, *args, **kwargs):
            if path.name == "blocked.json":
                raise PermissionError("shared")
            return read_bytes(path, *args, **kwargs)
        started = time.monotonic()
        with patch.object(Path, "read_bytes", autospec=True, side_effect=read), \
             patch.object(lab, "status_data", side_effect=blocked) as status, \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            result = lab.main(["wait", "--instance", "deadlines", "--timeout", "0.04", "--json"])
        value = json.loads(output.getvalue())
        self.assertEqual(result, 1)
        self.assertEqual(value["error_type"], "TimeoutError")
        self.assertEqual(status.call_count, 1)
        self.assertLess(time.monotonic() - started, 0.5)

    def test_ready_server_cannot_succeed_after_its_deadline(self):
        def late(**kwargs):
            time.sleep(0.03)
            return {"state": "running", "mode": "server"}
        with patch.object(lab, "status_data", side_effect=late), self.assertRaises(TimeoutError):
            lab.wait_for_ready(0.01)

    def test_wait_deadline_includes_selecting_a_locked_profile_manifest(self):
        read_bytes = Path.read_bytes
        def read(path, *args, **kwargs):
            if path.name == "instance.json":
                raise PermissionError("manifest shared")
            return read_bytes(path, *args, **kwargs)
        started = time.monotonic()
        with patch.object(Path, "read_bytes", autospec=True, side_effect=read), \
             patch.object(lab, "status_data") as status, \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            code = lab.main(["wait", "--instance", "deadlines", "--timeout", "0.04", "--json"])
        result = json.loads(output.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(result["error_type"], "TimeoutError")
        status.assert_not_called()
        self.assertIsNone(lab._deadline.get())
        self.assertLess(time.monotonic() - started, 0.5)

    def test_slow_body_does_not_reset_the_rpc_deadline(self):
        with slow_server("body") as port, patch.object(lab, "PORTS", {**lab.PORTS, "clients": port}):
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                lab.rpc("sessions.list", timeout=0.08)
            self.assertLess(time.monotonic() - started, 0.5)

    def test_slow_headers_are_bounded_as_well_as_the_body(self):
        with slow_server("headers") as port:
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                lab.local_http("GET", port, "/", timeout=0.08)
            self.assertLess(time.monotonic() - started, 0.5)

    def test_trickling_viewer_cannot_extend_a_wait_deadline(self):
        with slow_server("body") as port, patch.object(lab, "PORTS", {**lab.PORTS, "viewer": port}), \
             patch.object(lab, "status_data", return_value={"state": "running", "mode": "full"}), \
             patch.object(lab, "client_readiness", return_value={"ready": True}):
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                lab.wait_for_ready(0.08)
            self.assertLess(time.monotonic() - started, 0.5)

    def test_capped_http_body_closes_without_consuming_an_unbounded_stream(self):
        with slow_server("body") as port, self.assertRaisesRegex(ValueError, "exceeded"):
            lab.local_http("GET", port, "/", timeout=1, max_bytes=2)

    def test_complete_http_bodies_work_with_both_connection_lifetimes(self):
        for protocol in ("HTTP/1.0", "HTTP/1.1"):
            with self.subTest(protocol=protocol), slow_server("complete", protocol=protocol) as port:
                status, body = lab.local_http("GET", port, "/", timeout=1)
                self.assertEqual(status, 200)
                self.assertEqual(body, b"r" * 150000)

    def test_malformed_metadata_stays_a_structured_json_failure(self):
        for file, value in (("launch.json", None), ("lifecycle.json", {"version": 1, "phase": "starting", "owner": []}),
                            ("processes.json", []), ("processes.json", {"world": self.record(pid=-1)})):
            path = lab.LAB / file
            lab.write_json(path, value)
            try:
                with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
                    code = lab.main(["status", "--instance", "deadlines", "--json"])
                result = json.loads(output.getvalue())
                self.assertEqual(code, 1)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error_type"], "RuntimeError")
                self.assertIn("Invalid", result["error"])
            finally:
                path.unlink()

    def test_corrupt_manifest_is_rejected_without_an_attribute_error(self):
        lab.write_json(lab.LAB / "instance.json", None)
        with self.assertRaisesRegex(RuntimeError, "Invalid instance manifest"):
            lab.read_manifest(lab.LAB / "instance.json")

    def test_non_object_log_records_do_not_hide_a_good_state_sample(self):
        path = lab.LAB / "events.jsonl"
        path.write_text(json.dumps({"type": "state", "t": time.time() * 1000}) + '\nnull\n[]\n42\n{"t":')
        self.assertEqual(lab.state_stream(path)["last_type"], "state")

    def test_status_session_probe_uses_the_short_health_budget(self):
        record = self.record()
        with patch.object(lab, "records", return_value={"clients": record}), patch.object(lab, "owned", return_value=True), \
             patch.object(lab, "listeners", return_value={lab.PORTS["clients"]: record["pid"]}), \
             patch.object(lab, "rpc", side_effect=TimeoutError("slow SDK")) as rpc:
            value = lab.status_data()
        self.assertEqual(value["session_error"], "slow SDK")
        rpc.assert_called_once_with("sessions.list", timeout=2)


if __name__ == "__main__":
    unittest.main()
