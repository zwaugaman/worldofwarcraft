[CmdletBinding()]
param(
    [ValidateSet('start', 'status', 'list', 'wait', 'fight', 'stop', 'build', 'check', 'doctor', 'verify')]
    [string] $Action = 'status',
    [ValidatePattern('^[a-z][a-z0-9-]{0,39}$')]
    [string] $Instance = 'default',
    [ValidateRange(0.1, 10)]
    [double] $Speed,
    [ValidateSet('full', 'headless', 'server')]
    [string] $Mode,
    [ValidateRange(0.01, 86400)]
    [double] $Timeout = 120,
    [switch] $Json
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/windows_tools.ps1')
if ($env:OS -ne 'Windows_NT') { throw 'local.ps1 is the native Windows entry point; use just on Unix.' }
if ($PSBoundParameters.ContainsKey('Speed') -and $Action -ne 'start') {
    throw '-Speed applies only to start; stop the world before changing its speed.'
}
if ($PSBoundParameters.ContainsKey('Mode') -and $Action -ne 'start') {
    throw '-Mode applies only to start.'
}
if ($PSBoundParameters.ContainsKey('Timeout') -and $Action -ne 'wait') {
    throw '-Timeout applies only to wait.'
}
if ($Json -and $Action -notin @('start', 'stop', 'status', 'list', 'wait')) {
    throw '-Json applies to start, stop, status, list and wait.'
}
if ($PSBoundParameters.ContainsKey('Instance') -and $Action -in @('build', 'check', 'list')) {
    throw '-Instance applies to start, status, stop, fight, doctor and verify.'
}

Push-Location -LiteralPath $PSScriptRoot
try {
    switch ($Action) {
        'build' { Invoke-WindowsPython -Arguments @('scripts/windows_build.py', 'build') }
        'check' {
            $buildPackages = @(Invoke-WindowsPython -Arguments @('scripts/windows_build.py', 'packages'))
            # A check must not replace an executable that another chat is running.
            $checkOutput = "var/local/windows-check/build-$PID/"
            Invoke-WindowsGo -Arguments (@('build', '-p', '2', '-o', $checkOutput) + $buildPackages)
            $previousGoTmp = $env:GOTMPDIR
            try {
                # Keep test executables with the checkout's other build outputs.
                $env:GOTMPDIR = Join-Path $PSScriptRoot "$checkOutput/tmp"
                New-Item -ItemType Directory -Path $env:GOTMPDIR -Force | Out-Null
                Invoke-WindowsGo -Arguments (@('test', '-p', '2', '-timeout', '5m', './azsdk/...', './world', './gamelog', './runfiles/...', './trajectory', './internal/bench/account', './internal/bench/loadout', './internal/bench/monitor', './internal/raidphase', './scripts/raidpolicy') + $buildPackages)
            } finally {
                $env:GOTMPDIR = $previousGoTmp
            }
            Invoke-WindowsPython -Arguments @('-m', 'unittest', 'discover', '-s', 'scripts', '-p', 'test_*.py')
        }
        'doctor' { Invoke-WindowsPython -Arguments @('scripts/windows_verify.py', 'doctor', '--instance', $Instance) }
        'verify' { Invoke-WindowsPython -Arguments @('scripts/windows_verify.py', 'verify', '--instance', $Instance) }
        'fight' { Invoke-WindowsPython -Arguments @('scripts/two_character_combat.py', '--instance', $Instance) }
        default {
            $labArguments = @('scripts/windows_lab.py', $Action)
            if ($Action -ne 'list') { $labArguments += @('--instance', $Instance) }
            if ($PSBoundParameters.ContainsKey('Speed')) {
                $labArguments += @('--speed', $Speed.ToString([Globalization.CultureInfo]::InvariantCulture))
            }
            if ($PSBoundParameters.ContainsKey('Mode')) { $labArguments += @('--mode', $Mode) }
            if ($Action -eq 'wait') { $labArguments += @('--timeout', $Timeout.ToString([Globalization.CultureInfo]::InvariantCulture)) }
            if ($Json) { $labArguments += '--json' }
            Invoke-WindowsPython -Arguments $labArguments
        }
    }
} finally {
    Pop-Location
}
