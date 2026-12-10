"""The launcher must not mistake an unrelated web server for its own viewer."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import subprocess
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh.exe")


@unittest.skipUnless(os.name == "nt" and PWSH, "Requires PowerShell 7 on Windows")
class CommandCenterOwnershipTests(unittest.TestCase):
    def test_unowned_viewer_shaped_server_is_not_reused_or_stopped(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"controls":true}')

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            port = server.server_port
            record = ROOT / f"var/local/command-center-{port}.json"
            lock = ROOT / f"var/local/command-center-{port}.lock"
            if record.exists() or lock.exists():
                self.skipTest("The selected port already has launcher state")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                result = subprocess.run([PWSH, "-NoProfile", "-File", str(ROOT / "command-center.ps1"), "-Port", str(port)],
                                        capture_output=True, text=True, encoding="utf-8", timeout=45,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("belongs to another process", result.stdout + result.stderr)
                self.assertFalse(record.exists())
                self.assertTrue(thread.is_alive())
            finally:
                server.shutdown()
                thread.join(timeout=5)
                lock.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
