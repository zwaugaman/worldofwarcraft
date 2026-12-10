[CmdletBinding()]
param(
    [ValidateSet('setup', 'on', 'off', 'status', 'capture')]
    [string] $Action = 'status',
    [ValidatePattern('^[a-z][a-z0-9-]{0,39}$')]
    [string] $Instance = 'default',
    [ValidatePattern('^[A-Za-z]{2,12}$')]
    [string] $Target = 'Leeroywar',
    [string] $Client
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/windows_tools.ps1')
if ($env:OS -ne 'Windows_NT') { throw 'observer.ps1 requires Windows.' }
$arguments = @((Join-Path $PSScriptRoot 'scripts/windows_observer.py'), $Action, '--instance', $Instance, '--target', $Target)
if ($Client) { $arguments += @('--client', $Client) }
Invoke-WindowsPython -Arguments $arguments
