param(
    [ValidateSet('build', 'setup', 'start', 'resume', 'status', 'stop', 'check')]
    [string] $Action = 'status',
    [ValidateSet('raid', 'leveling')]
    [string] $Mode = 'raid',
    [string] $Instance = 'default'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/windows_tools.ps1')
if ($env:OS -ne 'Windows_NT') { throw 'scenario.ps1 requires Windows.' }
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Action -eq 'build') {
        Invoke-WindowsPython -Arguments @('scripts/windows_build.py', 'build')
    } else {
        Invoke-WindowsPython -Arguments @('scripts/scenario.py', $Action, $Mode, '--instance', $Instance)
    }
} finally {
    Pop-Location
}
