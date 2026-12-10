"""Verify native argument boundaries through Windows' real process parser."""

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
class NativeArgumentTests(unittest.TestCase):
    def test_spaces_unicode_quotes_empty_and_trailing_backslashes_survive(self):
        with tempfile.TemporaryDirectory(prefix="Leeroy args hé ") as directory:
            root = Path(directory)
            expected = ["", "space and héllo 🌍", 'return {name="Jev"}',
                        "C:\\screenshots with spaces\\", 'slashes\\\\"and quote', "\\\\server\\share\\"]
            output = root / "received.json"
            echo = root / "echo arguments.py"
            echo.write_text("import json,sys; from pathlib import Path; "
                            "Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:],ensure_ascii=False),encoding='utf-8')",
                            encoding="utf-8")
            payload = root / "arguments.json"
            payload.write_text(json.dumps({"exe": sys.executable, "args": [str(echo), str(output), *expected]}), encoding="utf-8")
            launcher = root / "launch.ps1"
            launcher.write_text('''param($Helper, $Payload)
$ErrorActionPreference = 'Stop'
. $Helper
$inputArguments = Get-Content -LiteralPath $Payload -Raw -Encoding utf8 | ConvertFrom-Json
$process = Start-Process -FilePath $inputArguments.exe -ArgumentList (ConvertTo-WindowsArgumentList -Arguments $inputArguments.args) -WindowStyle Hidden -PassThru -Wait
exit $process.ExitCode
''', encoding="utf-8")
            result = subprocess.run([PWSH, "-NoProfile", "-File", str(launcher),
                                     str(ROOT / "scripts/windows_arguments.ps1"), str(payload)],
                                    capture_output=True, text=True, encoding="utf-8", timeout=30,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), expected)


if __name__ == "__main__":
    unittest.main()
