"""Transactional native builds and Windows loaded-image compatibility."""

import ctypes
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import windows_build as builds
import windows_lab as lab


@unittest.skipUnless(os.name == "nt", "Native Windows builder")
class NativeBuildTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="Native tools hé ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.local = self.root / "var/local"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.packages = ["example/cmd/wow", "example/cmd/azsdk"]
        self.patches = [patch.object(builds, "go_executable", return_value="go.exe"),
                        patch.object(builds, "native_environment", return_value={"GOOS": "windows", "GOARCH": "amd64"}),
                        patch.object(builds, "command_packages", return_value=self.packages)]
        for pending in self.patches:
            pending.start()
            self.addCleanup(pending.stop)

    def compile(self, command, **kwargs):
        destination = Path(command[command.index("-o") + 1])
        for package in self.packages:
            (destination / (package.rsplit("/", 1)[-1] + ".exe")).write_bytes(b"MZnew complete executable")
        return subprocess.CompletedProcess(command, 0)

    def test_failed_compile_keeps_previous_manifest_and_binaries(self):
        previous = {"version": 1, "id": "before", "tools": {}}
        lab.write_json(self.local / "tool-build.json", previous)
        (self.bin / "wow.exe").write_bytes(b"MZoriginal")
        with patch.object(builds.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["go", "build"])):
            with self.assertRaises(subprocess.CalledProcessError):
                builds.build(self.root)
        self.assertEqual(lab.read_json(self.local / "tool-build.json"), previous)
        self.assertEqual((self.bin / "wow.exe").read_bytes(), b"MZoriginal")

    def test_incomplete_or_foreign_binary_is_not_published(self):
        previous = {"version": 1, "id": "before", "tools": {}}
        lab.write_json(self.local / "tool-build.json", previous)

        def bad_compile(command, **kwargs):
            directory = Path(command[command.index("-o") + 1])
            (directory / "wow.exe").write_bytes(b"ELF foreign binary")

        with patch.object(builds.subprocess, "run", side_effect=bad_compile), self.assertRaisesRegex(RuntimeError, "Windows executable"):
            builds.build(self.root)
        self.assertEqual(lab.read_json(self.local / "tool-build.json"), previous)

    def test_locked_bin_keeps_running_image_and_publishes_new_candidate(self):
        destination = self.bin / "azsdk.exe"
        destination.write_bytes(b"MZoriginal loaded image")
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                                      ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
        kernel.CreateFileW.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.CreateFileW(str(destination), 0x80000000, 3, None, 3, 0, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        try:
            with patch.object(builds.subprocess, "run", side_effect=self.compile):
                result = builds.build(self.root)
            self.assertEqual(result["pending_bin_tools"], ["azsdk"])
            self.assertEqual(destination.read_bytes(), b"MZoriginal loaded image")
            staged = builds.staged_tool("azsdk", self.root, self.local)
            self.assertEqual(staged.read_bytes(), b"MZnew complete executable")
            self.assertEqual((self.bin / "wow.exe").read_bytes(), b"MZnew complete executable")
            self.assertFalse(list(self.bin.glob("*.tmp")))
        finally:
            kernel.CloseHandle(handle)

    def test_manifest_cannot_select_an_executable_outside_build_directory(self):
        outside = self.root / "unrelated/wow.exe"
        outside.parent.mkdir()
        outside.write_bytes(b"MZnot a managed build")
        lab.write_json(self.local / "tool-build.json", {"version": 1, "tools": {"wow": "unrelated/wow.exe"}})
        with self.assertRaisesRegex(RuntimeError, "leaves its build directory"):
            builds.staged_tool("wow", self.root, self.local)
        self.assertEqual(outside.read_bytes(), b"MZnot a managed build")

    def test_runtime_uses_staged_build_and_respects_newer_manual_builds(self):
        with patch.object(builds.subprocess, "run", side_effect=self.compile):
            builds.build(self.root)
        staged = builds.staged_tool("azsdk", self.root, self.local)
        with patch.object(lab, "ROOT", self.root), patch.object(lab, "DEFAULT_LAB", self.local):
            self.assertEqual(lab.runtime_binary("azsdk"), staged)
            manual = self.bin / "azsdk-simulation.exe"
            manual.write_bytes(b"MZnewer manual build")
            newer = staged.stat().st_mtime_ns + 1_000_000_000
            os.utime(manual, ns=(newer, newer))
            self.assertEqual(lab.runtime_binary("azsdk"), manual)

    def test_new_worldserver_can_be_selected_without_replacing_existing_images(self):
        installed = self.local / "server/worldserver-simulation.exe"
        installed.parent.mkdir(parents=True)
        installed.write_bytes(b"MZexisting running world")
        staged = self.local / "server-builds/verified/worldserver.exe"
        staged.parent.mkdir(parents=True)
        staged.write_bytes(b"MZnew complete world")
        newer = installed.stat().st_mtime_ns + 1_000_000_000
        os.utime(staged, ns=(newer, newer))
        with patch.object(lab, "DEFAULT_LAB", self.local), patch.object(lab, "BINARIES", installed.parent):
            self.assertEqual(lab.runtime_binary("worldserver"), staged)
        self.assertEqual(installed.read_bytes(), b"MZexisting running world")


class NativeToolDiscoveryTests(unittest.TestCase):
    def test_cross_compile_settings_do_not_leak_into_native_build(self):
        with patch.dict(os.environ, {"GOOS": "linux", "GOARCH": "386", "GOWORK": "off"}), \
             patch.object(builds.subprocess, "check_output", return_value=json.dumps({"GOHOSTOS": "windows", "GOHOSTARCH": "amd64"})):
            env = builds.native_environment(Path("C:/native repo"), "go.exe")
            self.assertEqual((env["GOOS"], env["GOARCH"]), ("windows", "amd64"))
            self.assertTrue(env["GOWORK"].replace("\\", "/").endswith("native repo/go.work"))
            self.assertEqual(os.environ["GOOS"], "linux")

    def test_native_command_discovery_includes_extensions_and_excludes_supervisor(self):
        output = "example/cmd/azbench\nexample/cmd/azscenario\nexample/cmd/azassets\nexample/azsdk/cmd/wow\n"
        with patch.object(builds.subprocess, "check_output", return_value=output):
            packages = builds.command_packages(Path.cwd(), "go.exe", {})
        self.assertNotIn("example/cmd/azbench", packages)
        self.assertEqual(len(packages), 3)


if __name__ == "__main__":
    unittest.main()
