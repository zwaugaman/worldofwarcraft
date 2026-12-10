"""Observer screenshot transport under real Windows file-sharing constraints."""

import ctypes
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import windows_lab as lab
import windows_observer as observer


@unittest.skipUnless(os.name == "nt", "Windows screenshot publication")
class CaptureTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="Captures hé 🌍 ")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        pending = patch.object(lab, "LAB", self.directory)
        pending.start()
        self.addCleanup(pending.stop)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                                           ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        self.kernel.CreateFileW.restype = ctypes.c_void_p
        self.kernel.CloseHandle.argtypes = [ctypes.c_void_p]

    def lock_against_replacement(self, path):
        # Readers can still see the existing image; delete sharing is withheld.
        handle = self.kernel.CreateFileW(str(path), 0x80000000, 3, None, 3, 0, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        return handle

    def test_temporary_reader_lock_is_retried_before_replacing_complete_image(self):
        destination = self.directory / "frame.jpg"
        destination.write_bytes(b"original complete image")
        handle = self.lock_against_replacement(destination)
        timer = threading.Timer(0.15, lambda: self.kernel.CloseHandle(handle))
        timer.start()
        try:
            observer.write_capture(destination, b"new complete image", time.monotonic() + 2)
        finally:
            timer.join()
        self.assertEqual(destination.read_bytes(), b"new complete image")
        self.assertFalse(list(self.directory.glob("*.tmp")))

    def test_persistent_reader_lock_preserves_previous_image_and_cleans_temporary(self):
        destination = self.directory / "frame.jpg"
        destination.write_bytes(b"original complete image")
        handle = self.lock_against_replacement(destination)
        started = time.monotonic()
        try:
            with self.assertRaisesRegex(TimeoutError, "stayed locked"):
                observer.write_capture(destination, b"new complete image", started + 0.08)
            self.assertLess(time.monotonic() - started, 0.5)
            self.assertEqual(destination.read_bytes(), b"original complete image")
            self.assertFalse(list(self.directory.glob("*.tmp")))
        finally:
            self.kernel.CloseHandle(handle)
        observer.write_capture(destination, b"new complete image", time.monotonic() + 2)
        self.assertEqual(destination.read_bytes(), b"new complete image")

    def test_capture_ignores_partial_stale_and_disappearing_files(self):
        eye = observer.Observer()
        eye.state = {"character": "Observerfixture", "target": "Leeroywar"}
        screenshots = eye.client / "Screenshots"
        screenshots.mkdir(parents=True)
        requested = time.time_ns()
        # Transport fixtures exercise completeness markers; no renderer is run.
        complete = b"\xff\xd8complete frame fixture\xff\xd9"
        names = {"old": (complete, requested - 1_000_000_000),
                 "partial": (b"\xff\xd8still writing", requested + 2_000_000_000),
                 "missing": (complete, requested + 3_000_000_000),
                 "fresh": (complete, requested + 1_000_000_000)}
        for name, (data, stamp) in names.items():
            path = screenshots / f"WoWScrnShot_{name}.jpg"
            path.write_bytes(data)
            os.utime(path, ns=(stamp, stamp))
        stat = Path.stat

        def disappearing(path, *args, **kwargs):
            if path.name == "WoWScrnShot_missing.jpg":
                raise FileNotFoundError("fixture cleanup raced with enumeration")
            return stat(path, *args, **kwargs)

        with patch.object(eye, "running", return_value=True), \
                patch.object(observer.time, "time_ns", return_value=requested), \
                patch.object(Path, "stat", autospec=True, side_effect=disappearing):
            eye.capture()
        metadata = lab.read_json(eye.directory / "last-capture.json")
        self.assertEqual(Path(metadata["source"]).name, "WoWScrnShot_fresh.jpg")
        self.assertEqual(Path(metadata["image"]).read_bytes(), complete)
        self.assertEqual(metadata["requested_ns"], requested)
        self.assertEqual(metadata["captured_mtime_ns"], names["fresh"][1])
        self.assertFalse(list((self.directory / "screenshots").glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()
