"""Unicode JSON interoperability with Windows code pages and PowerShell BOMs."""

import codecs
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

import windows_lab as lab


class JsonEncodingTests(unittest.TestCase):
    def test_utf8_and_powershell_boms_preserve_non_ascii_values(self):
        expected = {"folder": "C:\\Users\\Jérôme\\世界 🌍", "target": "Leeroywar"}
        text = json.dumps(expected, ensure_ascii=False)
        variants = [text.encode("utf-8"), text.encode("utf-8-sig"), text.encode("utf-16"),
                    codecs.BOM_UTF16_BE + text.encode("utf-16-be")]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            for data in variants:
                with self.subTest(bom=data[:3]):
                    path.write_bytes(data)
                    self.assertEqual(lab.read_json(path), expected)

    def test_invalid_encoding_and_partial_json_still_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.json"
            for data in (b'\xff\xfe{', b'{"name":"\xff"}', b'{"state":'):
                with self.subTest(data=data):
                    path.write_bytes(data)
                    with self.assertRaises((UnicodeError, ValueError)):
                        lab.read_json(path)

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_transient_windows_sharing_denial_is_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            lab.write_json(path, {"ready": True})
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                                          ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
            kernel.CreateFileW.restype = ctypes.c_void_p
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None)
            self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
            timer = threading.Timer(0.15, lambda: kernel.CloseHandle(handle))
            timer.start()
            try:
                self.assertEqual(lab.read_json(path), {"ready": True})
            finally:
                timer.join()

    @unittest.skipUnless(os.name == "nt", "Windows ANSI locale")
    def test_new_scenario_plan_decodes_utf8_tool_output_with_utf8_mode_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenario = root / "scenarios/raid"
            scenario.mkdir(parents=True)
            lab.write_json(scenario / "state.json", {"rpc_port": 19080, "viewer_port": 19081})
            expected = {"scenario": {"Agents": [{"Char": "Leeroywar"}]}, "folder": "世界 🌍"}
            payload = root / "tool-output.json"
            payload.write_text(json.dumps(expected, ensure_ascii=False), encoding="utf-8")
            code = '''import json,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import windows_lab as lab
from scenario import Scenario
lab.LAB = Path(sys.argv[2])
run = lab.run
def tool(arguments, **kwargs):
    return run([sys.executable, '-X', 'utf8=0', '-c',
                'import sys; sys.stdout.buffer.write(open(sys.argv[1], "rb").read())', sys.argv[3]], **kwargs)
with patch.object(lab, 'runtime_binary', return_value=sys.executable), patch.object(lab, 'run', side_effect=tool):
    selected = Scenario('raid')
print(json.dumps(selected.plan))
'''
            result = subprocess.run([sys.executable, "-X", "utf8=0", "-c", code,
                                     str(Path(__file__).resolve().parent), str(root), str(payload)],
                                    env={**os.environ, "PYTHONUTF8": "0"}, capture_output=True,
                                    text=True, encoding="ascii", timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), expected)
            self.assertEqual(lab.read_json(scenario / "plan.json"), expected)

    @unittest.skipUnless(os.name == "nt", "Windows ANSI locale")
    def test_scenario_reopens_unicode_plan_and_state_with_utf8_mode_disabled(self):
        with tempfile.TemporaryDirectory(prefix="Scenario hé ") as directory:
            root = Path(directory)
            scenario = root / "scenarios/raid"
            scenario.mkdir(parents=True)
            expected = "C:\\Users\\Jérôme\\世界 🌍"
            plan = {"scenario": {"Agents": [{"Char": "Leeroywar"}]}, "folder": expected}
            (scenario / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            (scenario / "state.json").write_text(json.dumps({"rpc_port": 19080, "viewer_port": 19081,
                                                            "folder": expected}, ensure_ascii=False), encoding="utf-16")
            code = '''import json,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
import windows_lab as lab
from scenario import Scenario
lab.LAB = Path(sys.argv[2])
with patch.object(lab, 'run', side_effect=AssertionError('existing plan must be reused')):
    selected = Scenario('raid')
print(json.dumps({'plan': selected.plan['folder'], 'state': selected.state['folder'], 'names': selected.names}))
'''
            env = {**os.environ, "PYTHONUTF8": "0"}
            result = subprocess.run([sys.executable, "-X", "utf8=0", "-c", code,
                                     str(Path(__file__).resolve().parent), str(root)],
                                    env=env, capture_output=True, text=True, encoding="ascii", timeout=20,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), {"plan": expected, "state": expected, "names": ["Leeroywar"]})


if __name__ == "__main__":
    unittest.main()
