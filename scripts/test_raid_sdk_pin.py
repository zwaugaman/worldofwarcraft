"""Runtime attribution must describe the live process, including candidate trials."""
from pathlib import Path
import hashlib
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from raid_tactics import select_sdk_runtime,freeze_sources,source_text


class SdkPinTests(unittest.TestCase):
    def test_default_uses_the_verified_owned_process_and_copies_its_identity(self):
        record={"exe":str(Path("active.exe").resolve()),"pid":123,"created":456}
        with patch("raid_tactics.lab.record_owned",return_value=True):
            pin,observed=select_sdk_runtime(None,record)
        self.assertEqual(pin,Path(record["exe"]))
        record["pid"]=999
        self.assertEqual(observed["pid"],123)

    def test_explicit_different_binary_fails_before_any_game_actions(self):
        with tempfile.TemporaryDirectory() as root:
            record={"exe":str(Path(root)/"active.exe")}
            with patch("raid_tactics.lab.record_owned",return_value=True):
                with self.assertRaisesRegex(ValueError,"Active raid SDK differs"):
                    select_sdk_runtime(Path(root)/"candidate.exe",record)

    def test_matching_explicit_pin_retains_live_identity(self):
        record={"exe":str(Path("active.exe").resolve()),"pid":123}
        with patch("raid_tactics.lab.record_owned",return_value=True):
            pin,observed=select_sdk_runtime(record["exe"],record)
        self.assertEqual(pin,Path(record["exe"]))
        self.assertEqual(observed,record)

    def test_stale_process_is_not_relabelled_as_a_running_candidate(self):
        record={"exe":str(Path("old.exe").resolve()),"pid":123}
        with patch("raid_tactics.lab.record_owned",return_value=False):
            pin,observed=select_sdk_runtime("candidate.exe",record)
        self.assertEqual(pin,Path("candidate.exe").resolve())
        self.assertIsNone(observed)


class SourceSnapshotTests(unittest.TestCase):
    def test_later_shared_edits_cannot_change_the_retained_driver(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);scripts=root/"scripts";scripts.mkdir()
            attempt=root/"attempt";attempt.mkdir()
            before=b"-- original driver\r\nreturn 1\r\n"
            (scripts/"driver.lua").write_bytes(before)
            raid=SimpleNamespace()
            with patch("raid_tactics.lab.ROOT",root),patch("raid_tactics.SOURCE_FILES",("driver.lua",)):
                hashes=freeze_sources(raid,attempt)
                (scripts/"driver.lua").write_text("return 2")
                self.assertEqual(source_text(raid,"driver.lua"),before.decode())
                self.assertEqual(freeze_sources(raid,attempt),hashes)
                self.assertEqual((attempt/"source/driver.lua").read_bytes(),before)
                self.assertEqual(hashes["driver.lua"],hashlib.sha256(before).hexdigest())

    def test_missing_source_fails_before_publishing_a_partial_snapshot(self):
        with tempfile.TemporaryDirectory() as root:
            root=Path(root);(root/"scripts").mkdir()
            (root/"scripts/driver.lua").write_text("return 1")
            raid=SimpleNamespace()
            with patch("raid_tactics.lab.ROOT",root),patch("raid_tactics.SOURCE_FILES",("driver.lua","missing.lua")):
                with self.assertRaises(FileNotFoundError):
                    freeze_sources(raid,root)
            self.assertFalse(hasattr(raid,"source_scripts"))
            self.assertFalse((root/"source").exists())


if __name__=="__main__":
    unittest.main()
