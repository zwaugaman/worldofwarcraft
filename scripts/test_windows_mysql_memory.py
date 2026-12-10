"""Future local MySQL launches omit optional Performance Schema allocations."""
from contextlib import ExitStack
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import windows_lab as lab


class MysqlMemoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for name, value in {"INSTANCE": "memory-test", "LAB": self.root,
                            "LOGS": self.root / "logs"}.items():
            self.stack.enter_context(patch.object(lab, name, value))

    def test_fresh_database_initialization_disables_instrumentation(self):
        with patch.object(lab, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            lab.initialize_mysql()
        arguments = [str(item) for item in run.call_args.args[0]]
        self.assertIn("--initialize-insecure", arguments)
        self.assertIn("--performance-schema=OFF", arguments)
        self.assertIn(f"--datadir={(self.root / 'mysql-data').as_posix()}", arguments)

    def test_existing_database_is_not_reinitialized(self):
        data = self.root / "mysql-data/mysql"
        data.mkdir(parents=True)
        saved = data / "retained"
        saved.write_bytes(b"preserved database")
        with patch.object(lab, "run") as run:
            lab.initialize_mysql()
        run.assert_not_called()
        self.assertEqual(saved.read_bytes(), b"preserved database")

    def start_until_database(self, listening=False):
        for name in ("check_simulation_start", "migrate_default_records", "preflight_ports", "lifecycle_stage",
                     "write_json", "configure", "initialize_mysql"):
            self.stack.enter_context(patch.object(lab, name))
        self.stack.enter_context(patch.object(lab, "launch_mode", return_value="server"))
        self.stack.enter_context(patch.object(lab, "records", return_value={}))
        self.stack.enter_context(patch.object(lab, "listening", return_value=listening))

    def test_future_server_start_disables_instrumentation_and_keeps_buffer_and_routing(self):
        self.start_until_database()
        with patch.object(lab, "spawn", side_effect=RuntimeError("stop before native launch")) as spawn:
            with self.assertRaisesRegex(RuntimeError, "stop before native launch"):
                lab._start(.5, mode="server")
        self.assertEqual(spawn.call_count, 1)
        self.assertEqual(spawn.call_args.args[0], "mysql")
        arguments = [str(item) for item in spawn.call_args.args[1]]
        self.assertIn("--performance-schema=OFF", arguments)
        self.assertIn("--innodb-buffer-pool-size=134217728", arguments)
        self.assertIn(f"--port={lab.PORTS['mysql']}", arguments)
        self.assertIn(f"--datadir={(self.root / 'mysql-data').as_posix()}", arguments)

    def test_listening_database_is_not_restarted_or_reconfigured(self):
        self.start_until_database(listening=True)
        with patch.object(lab, "spawn") as spawn, \
                patch.object(lab, "provision_mysql", side_effect=RuntimeError("stop after existing database")):
            with self.assertRaisesRegex(RuntimeError, "stop after existing database"):
                lab._start(.5, mode="server")
        spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
