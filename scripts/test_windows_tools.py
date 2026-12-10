"""Shared PowerShell runtime discovery, UTF-8, and environment restoration."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh.exe")


@unittest.skipUnless(os.name == "nt" and PWSH, "Requires PowerShell 7 on Windows")
class RuntimeDiscoveryTests(unittest.TestCase):
    def shell(self, program, *args):
        with tempfile.TemporaryDirectory(prefix="Runtime hé ") as directory:
            script = Path(directory) / "probe.ps1"
            script.write_text(program, encoding="utf-8")
            return subprocess.run([PWSH, "-NoProfile", "-File", str(script),
                                   str(ROOT / "scripts/windows_tools.ps1"), *map(str, args)],
                                  capture_output=True, text=True, encoding="utf-8", timeout=45,
                                  creationflags=subprocess.CREATE_NO_WINDOW)

    def test_failed_launcher_falls_back_even_with_terminating_native_errors(self):
        result = self.shell('''param($Helper, $Python)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. $Helper
function Get-Command {
    param($Name, $CommandType, $ErrorAction)
    if ($Name -eq 'py.exe') { return @{Source=(Join-Path $env:SystemRoot 'System32/where.exe')} }
    if ($Name -eq 'python.exe') { return @{Source=$Python} }
}
Invoke-WindowsPython -Arguments @('-c', 'import json; print(json.dumps({"text":"héllo 🌍"},ensure_ascii=False))')
''', sys.executable)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), {"text": "héllo 🌍"})

    def test_script_failure_is_not_retried_with_a_different_interpreter(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "calls"
            code = "import sys; from pathlib import Path; p=Path(sys.argv[1]); p.write_text(p.read_text()+'x' if p.exists() else 'x'); sys.exit(7)"
            result = self.shell('''param($Helper, $Python, $Code, $Marker)
$ErrorActionPreference = 'Stop'
. $Helper
function Get-Command {
    param($Name, $CommandType, $ErrorAction)
    return @{Source=$Python}
}
Invoke-WindowsPython -Arguments @('-c', $Code, $Marker)
''', sys.executable, code, marker)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(marker.read_text(), "x")

    def test_native_go_settings_are_scoped_to_the_command(self):
        result = self.shell('''param($Helper, $Root)
$ErrorActionPreference = 'Stop'
. $Helper
$env:GOOS='linux'; $env:GOARCH='386'; $env:GOWORK='off'
$values = ((Invoke-WindowsGo -Root $Root -Arguments @('env','-json','GOOS','GOARCH','GOWORK')) -join "`n") | ConvertFrom-Json
@{native=$values; restored=@{GOOS=$env:GOOS;GOARCH=$env:GOARCH;GOWORK=$env:GOWORK}} | ConvertTo-Json -Depth 4
''', ROOT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["native"]["GOOS"], "windows")
        self.assertEqual(Path(data["native"]["GOWORK"]), ROOT / "go.work")
        self.assertEqual(data["restored"], {"GOOS": "linux", "GOARCH": "386", "GOWORK": "off"})

    def test_failed_go_command_also_restores_cross_compile_settings(self):
        result = self.shell('''param($Helper, $Root)
$ErrorActionPreference = 'Stop'
. $Helper
$env:GOOS='linux'; $env:GOARCH='386'; $env:GOWORK='off'
$failed = $false
try { Invoke-WindowsGo -Root $Root -Arguments @('compatibility-missing-command') }
catch { $failed = $true }
@{failed=$failed;GOOS=$env:GOOS;GOARCH=$env:GOARCH;GOWORK=$env:GOWORK} | ConvertTo-Json
''', ROOT)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), {"failed": True, "GOOS": "linux", "GOARCH": "386", "GOWORK": "off"})


if __name__ == "__main__":
    unittest.main()
