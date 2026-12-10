"""Ownership and independent lifetime of the optional renderer."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import windows_lab as lab
import windows_observer as observer


class ObserverOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.patch = patch.object(lab, "LAB", Path(self.temporary.name))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.eye = observer.Observer()

    def test_reused_pid_is_not_our_renderer(self):
        self.eye.state["process"] = {"pid": 123, "exe": str(Path("Wow.exe").resolve()), "created": 99}
        with patch.object(lab, "process_identity", return_value={"exe": str(Path("Wow.exe").resolve()), "created": 100}):
            self.assertFalse(self.eye.running())
            with patch.object(lab, "soap") as soap:
                self.eye.off()
                soap.assert_not_called()

    def test_existing_account_is_not_reset(self):
        with patch.object(self.eye, "require_realm"), patch.object(lab, "sql", return_value="77"), patch.object(lab, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "outside this observer"):
                self.eye.provision("Leeroywar")
            run.assert_not_called()

    def test_open_is_idempotent_and_does_not_relogin_agents(self):
        with patch.object(self.eye, "require_realm"), patch.object(self.eye, "running", return_value=True), patch.object(self.eye, "provision") as provision, patch.object(observer.subprocess, "Popen") as popen:
            self.eye.on(Path("unused"), "Leeroywar")
            provision.assert_not_called()
            popen.assert_not_called()

    def test_scaled_world_is_left_untouched(self):
        records = {name: {"pid": i} for i, name in enumerate(("mysql", "auth", "world"), 1)}
        by_port = {lab.PORTS[name]: row["pid"] for name, row in records.items()}
        with patch.object(lab, "records", return_value=records), patch.object(lab, "owned", return_value=True), patch.object(lab, "listener_pid", side_effect=by_port.get), patch.object(lab, "clock_state", return_value={"speed": 2}), patch.object(lab, "spawn") as spawn:
            with self.assertRaisesRegex(RuntimeError, "requires a 1x world"):
                self.eye.require_realm()
            spawn.assert_not_called()

    def test_other_accounts_character_is_refused(self):
        self.eye.state = {"account": "leeroyobserver", "account_id": 8, "character": "Leeroyeye", "prepared": True}
        with patch.object(self.eye, "require_realm"), patch.object(lab, "sql", side_effect=["8", "9"]), patch.object(lab, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "ownership"):
                self.eye.provision("Leeroywar")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
