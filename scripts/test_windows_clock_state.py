"""Clock status reads must handle the same Windows faults as other metadata."""
import ctypes
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import windows_lab as lab


class ClockStateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "clock.state"
        selected = patch.object(lab, "SIM_CLOCK", self.path)
        selected.start()
        self.addCleanup(selected.stop)

    def test_overflowing_state_is_rejected_without_rewriting_it(self):
        for wall, game in ((2**63, 1), (1, 2**63), (10**100, 1)):
            content = f"LEEROY_SIM_CLOCK_V1 1 {wall} {game}\n"
            self.path.write_text(content)
            with self.subTest(wall=wall, game=game), self.assertRaisesRegex(RuntimeError, "Invalid simulation clock"):
                lab.clock_state()
            self.assertEqual(self.path.read_text(), content)

    def test_clock_read_retries_stay_inside_the_callers_deadline(self):
        self.path.write_text("LEEROY_SIM_CLOCK_V1 1 1 1\n")
        started = time.monotonic()
        with patch.object(Path, "read_text", side_effect=PermissionError("shared")), \
             patch.object(Path, "read_bytes", side_effect=PermissionError("shared")):
            with self.assertRaises(TimeoutError), lab.deadline_scope(started + 0.04):
                lab.clock_state()
        self.assertLess(time.monotonic() - started, 0.5)

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_native_temporary_read_lock_is_retried(self):
        self.path.write_text("LEEROY_SIM_CLOCK_V1 2 1 2\n")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                                      ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        kernel.CreateFileW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.CreateFileW(str(self.path), 0x80000000, 0, None, 3, 0, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        timer = threading.Timer(0.15, lambda: kernel.CloseHandle(handle))
        timer.start()
        try:
            self.assertEqual(lab.clock_state(), {"speed": 2, "wall_ns": 1, "game_ns": 2})
        finally:
            timer.join()

    def test_absent_clock_is_optional_and_malformed_numbers_are_explicit(self):
        self.assertIsNone(lab.clock_state())
        for content in ("LEEROY_SIM_CLOCK_V1 1 not-a-time 1",
                        "LEEROY_SIM_CLOCK_V1 nan 1 1",
                        "LEEROY_SIM_CLOCK_V1 1 1_000 1"):
            self.path.write_text(content)
            with self.subTest(content=content), self.assertRaisesRegex(RuntimeError, "Invalid simulation clock"):
                lab.clock_state()


if __name__ == "__main__":
    unittest.main()
