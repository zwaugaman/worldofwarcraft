"""Static client installation on Windows; never launch a graphical client."""

import errno
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import windows_lab as lab
import windows_observer as observer


@unittest.skipUnless(os.name == "nt", "Native Windows client installation")
class ObserverAssetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="Observer assets hé ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "Original client 🌍"
        self.files = {"Wow.exe": b"MZstock client fixture", "client.DLL": b"DLL fixture",
                      "Data/base.MPQ": b"static assets" * 1024,
                      "Data/enUS/locale-enUS.MPQ": b"locale assets"}
        for relative, data in self.files.items():
            path = self.source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (self.source / "Data/enUS/realmlist.wtf").write_text("original realm", encoding="ascii")
        for pending in (patch.object(lab, "LAB", self.root / "private realm"),
                        patch.object(observer, "STOCK_CLIENT_SHA256", hashlib.sha256(self.files["Wow.exe"]).hexdigest())):
            pending.start()
            self.addCleanup(pending.stop)
        self.eye = observer.Observer()
        self.eye.state = {"account": "observerfixture"}

    def test_same_volume_uses_real_hard_links_and_private_settings(self):
        self.eye.install(self.source, "Leeroywar")
        for relative in self.files:
            self.assertTrue(os.path.samefile(self.source / relative, self.eye.client / relative))
        self.assertEqual((self.source / "Data/enUS/realmlist.wtf").read_text(), "original realm")
        self.assertIn("127.0.0.1", (self.eye.client / "Data/enUS/realmlist.wtf").read_text())
        self.eye.install(self.source, "Leeroymage")
        self.assertIn('"Leeroymage"', (self.eye.client / "Interface/AddOns/LeeroyObserver/Settings.lua").read_text())

    def test_other_volume_copies_assets_and_reuses_identical_copies(self):
        with patch.object(observer.os, "link", side_effect=OSError(errno.EXDEV, "different volume")):
            self.eye.install(self.source, "Leeroywar")
        for relative, data in self.files.items():
            self.assertEqual((self.eye.client / relative).read_bytes(), data)
            self.assertEqual((self.source / relative).read_bytes(), data)
            self.assertFalse(os.path.samefile(self.source / relative, self.eye.client / relative))
        with patch.object(observer.os, "link", side_effect=AssertionError("existing copy was not reused")), \
                patch.object(observer.shutil, "copyfile", wraps=shutil.copyfile) as copied:
            self.eye.install(self.source, "Leeroymage")
        self.assertTrue(all("AddOns" in str(call.args[1]) for call in copied.call_args_list))
        self.assertFalse(list(self.eye.client.rglob("*.tmp")))

    def test_filesystem_without_hard_links_uses_copy_fallback(self):
        import ctypes
        original = self.source / "Wow.exe"
        destination = self.root / "FAT-like destination/Wow.exe"
        with patch.object(observer.os, "link", side_effect=ctypes.WinError(50)):
            observer.install_asset(original, destination)
        self.assertEqual(destination.read_bytes(), original.read_bytes())

    def test_interrupted_copy_never_publishes_partial_asset_and_can_retry(self):
        original, destination = self.source / "Wow.exe", self.root / "destination/Wow.exe"

        def incomplete(source, target):
            Path(target).write_bytes(b"MZpartial")
            raise OSError(errno.ENOSPC, "fixture full disk")

        with patch.object(observer.os, "link", side_effect=OSError(errno.EXDEV, "different volume")), \
                patch.object(observer.shutil, "copyfile", side_effect=incomplete):
            with self.assertRaises(OSError):
                observer.install_asset(original, destination)
        self.assertFalse(destination.exists())
        self.assertFalse(list(destination.parent.glob("*.tmp")))
        self.assertEqual(original.read_bytes(), self.files["Wow.exe"])
        with patch.object(observer.os, "link", side_effect=OSError(errno.EXDEV, "different volume")):
            observer.install_asset(original, destination)
        self.assertEqual(destination.read_bytes(), original.read_bytes())

    def test_existing_different_file_with_identical_size_and_time_is_preserved(self):
        original, destination = self.source / "Wow.exe", self.root / "Wow.exe"
        destination.write_bytes(b"X" * original.stat().st_size)
        os.utime(destination, ns=(original.stat().st_atime_ns, original.stat().st_mtime_ns))
        with self.assertRaisesRegex(RuntimeError, "differs"):
            observer.install_asset(original, destination)
        self.assertEqual(destination.read_bytes(), b"X" * original.stat().st_size)

    def test_existing_different_tail_is_detected_beyond_first_chunk(self):
        original, destination = self.source / "large.MPQ", self.root / "large.MPQ"
        original.write_bytes(b"a" * (1024 * 1024) + b"tail")
        destination.write_bytes(b"a" * (1024 * 1024) + b"else")
        with self.assertRaisesRegex(RuntimeError, "differs"):
            observer.install_asset(original, destination)
        self.assertTrue(destination.read_bytes().endswith(b"else"))

    def test_file_created_during_copy_is_not_overwritten(self):
        original, destination = self.source / "Wow.exe", self.root / "destination/Wow.exe"
        copyfile = shutil.copyfile

        def competing_copy(source, target):
            copyfile(source, target)
            destination.write_bytes(b"another owner's file")

        with patch.object(observer.os, "link", side_effect=OSError(errno.EXDEV, "different volume")), \
                patch.object(observer.shutil, "copyfile", side_effect=competing_copy):
            with self.assertRaises(FileExistsError):
                observer.install_asset(original, destination)
        self.assertEqual(destination.read_bytes(), b"another owner's file")
        self.assertFalse(list(destination.parent.glob("*.tmp")))

    def test_missing_source_is_reported_without_copy_fallback(self):
        with patch.object(observer.shutil, "copyfile") as copy:
            with self.assertRaises(FileNotFoundError):
                observer.install_asset(self.root / "missing", self.root / "destination/Wow.exe")
        copy.assert_not_called()

    def test_client_sources_inside_private_runtime_are_refused(self):
        for source in (self.eye.client, self.eye.client / "nested source", self.eye.client.parent):
            with self.subTest(source=source), self.assertRaisesRegex(RuntimeError, "outside the observer runtime"):
                self.eye.install(source, "Leeroywar")


if __name__ == "__main__":
    unittest.main()
