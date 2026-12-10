param(
    [ValidateRange(1024, 65535)][int] $Port = 8801,
    [string] $Rpc = 'http://127.0.0.1:8780/rpc',
    [string] $Screenshots = '',
    [switch] $ReadOnly,
    [switch] $Stop
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/windows_arguments.ps1')
. (Join-Path $PSScriptRoot 'scripts/windows_tools.ps1')
$labDir = Join-Path $PSScriptRoot 'var/local'
$recordPath = Join-Path $labDir "command-center-$Port.json"
$legacyExePath = Join-Path $PSScriptRoot 'bin/azview-center.exe'
$buildRoot = Join-Path $labDir "command-centers/$Port"

function Resolve-CommandCenterDirectory([string] $Path) {
    $full = [IO.Path]::GetFullPath($Path)
    if ($full -eq [IO.Path]::GetPathRoot($full)) { return $full }
    $full.TrimEnd([char[]]'\/')
}

function Get-OwnedCommandCenter {
    if (-not (Test-Path -LiteralPath $recordPath -PathType Leaf)) { return $null }
    $record = Get-Content -LiteralPath $recordPath -Raw -Encoding utf8 | ConvertFrom-Json
    if (-not $record.exe -or $record.port -ne $Port) { return $null }
    $candidate = [IO.Path]::GetFullPath([string] $record.exe)
    $prefix = [IO.Path]::GetFullPath($buildRoot) + [IO.Path]::DirectorySeparatorChar
    $allowed = $candidate -eq $legacyExePath -or (
        $candidate.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and
        [IO.Path]::GetFileName($candidate) -eq 'azview.exe'
    )
    if (-not $allowed) { return $null }
    $process = Get-Process -Id $record.pid -ErrorAction SilentlyContinue
    if ($process -and $process.Path -eq $candidate -and
        $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $record.startedTicks) {
        return @{ Process = $process; Record = $record }
    }
    return $null
}

New-Item -ItemType Directory -Force -Path $labDir | Out-Null
try {
    $operationLock = [IO.File]::Open((Join-Path $labDir "command-center-$Port.lock"),
        [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
} catch [IO.IOException] {
    throw "Another command-center command is using port $Port; retry when it finishes."
}

try {
    $owned = Get-OwnedCommandCenter
    if ($Stop) {
        if ($owned) {
            Stop-Process -Id $owned.Process.Id
            $owned.Process.WaitForExit(5000) | Out-Null
            Write-Output "Stopped command center on port $Port. Game services keep running."
        } else {
            Write-Output 'The recorded command center is no longer running or is not owned by this launcher.'
        }
        if (Test-Path -LiteralPath $recordPath) { Remove-Item -LiteralPath $recordPath }
        return
    }

    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    if ($listeners.Count) {
        if (-not $owned -or @($listeners | Where-Object { $_.OwningProcess -ne $owned.Process.Id }).Count) {
            throw "Port $Port belongs to another process; leaving it untouched. Choose another -Port."
        }
        $current = Invoke-RestMethod "http://127.0.0.1:$Port/api/command/state" -TimeoutSec 2
        if ($null -eq $current.controls) { throw "The owned command center on port $Port is not ready." }
        if ([bool]$current.controls -ne (-not $ReadOnly)) {
            throw "Command center on port $Port is running with a different control mode; stop it before changing -ReadOnly."
        }
        if ($owned.Record.PSObject.Properties.Name -contains 'rpc') {
            $shotsPath = if ($Screenshots) { Resolve-CommandCenterDirectory $Screenshots } else { Join-Path $labDir 'screenshots' }
            if ((-not $ReadOnly -and $owned.Record.rpc -ne $Rpc) -or $owned.Record.screenshots -ne $shotsPath) {
                throw "Command center on port $Port is running with different settings; stop it before changing them."
            }
        } elseif ($PSBoundParameters.ContainsKey('Rpc') -or $PSBoundParameters.ContainsKey('Screenshots')) {
            throw "This command center has no saved settings; stop it before changing -Rpc or -Screenshots."
        }
        Write-Output "Command center already available: http://127.0.0.1:$Port/command"
        return
    }
    if ($owned) {
        Stop-Process -Id $owned.Process.Id
        $owned.Process.WaitForExit(5000) | Out-Null
    }

    # Every launch builds a separate executable: Windows locks running images.
    $buildDir = Join-Path $buildRoot ([Guid]::NewGuid().ToString('N'))
    $exePath = Join-Path $buildDir 'azview.exe'
    New-Item -ItemType Directory -Force -Path $buildDir, (Join-Path $labDir 'logs') | Out-Null
    if (-not $Screenshots) { $Screenshots = Join-Path $labDir 'screenshots' }
    $Screenshots = Resolve-CommandCenterDirectory $Screenshots
    New-Item -ItemType Directory -Force -Path $Screenshots | Out-Null
    Push-Location -LiteralPath $PSScriptRoot
    try {
        Invoke-WindowsGo -Arguments @('build', '-p', '2', '-o', $exePath, './cmd/azview')
    } finally { Pop-Location }

    $viewerArgs = @('live', (Join-Path $labDir 'events/Leeroywar.events.jsonl'), (Join-Path $labDir 'events/Leeroymage.events.jsonl'),
        '--host', '127.0.0.1', '--port', "$Port", '--data', (Join-Path $PSScriptRoot 'data'),
        '--screenshots', $Screenshots, '--command-log', (Join-Path $labDir 'command-history.jsonl'), '--since', '10080m')
    if (-not $ReadOnly) { $viewerArgs += @('--rpc', $Rpc) }
    $centerProcess = $null
    try {
        $centerProcess = Start-Process -FilePath $exePath -ArgumentList (ConvertTo-WindowsArgumentList -Arguments $viewerArgs) -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $labDir "logs/command-center-$Port.stdout.log") `
            -RedirectStandardError (Join-Path $labDir "logs/command-center-$Port.stderr.log")
        @{ pid = $centerProcess.Id; exe = $exePath; port = $Port; startedTicks = $centerProcess.StartTime.ToUniversalTime().Ticks.ToString();
           rpc = $Rpc; screenshots = $Screenshots } |
            ConvertTo-Json | Set-Content -LiteralPath $recordPath -Encoding utf8
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            if ($centerProcess.HasExited) { throw "Command center exited. See var/local/logs/command-center-$Port.stderr.log." }
            try {
                $null = Invoke-WebRequest "http://127.0.0.1:$Port/command" -TimeoutSec 1
                Write-Output "Command center: http://127.0.0.1:$Port/command"
                Write-Output "Stop only this viewer: ./command-center.ps1 -Port $Port -Stop"
                return
            } catch { Start-Sleep -Milliseconds 500 }
        }
        throw "Command center startup timed out; inspect var/local/logs/command-center-$Port.stderr.log."
    } catch {
        $failed = Get-OwnedCommandCenter
        if ($failed) { Stop-Process -Id $failed.Process.Id }
        if (Test-Path -LiteralPath $recordPath) { Remove-Item -LiteralPath $recordPath }
        throw
    }
} finally {
    $operationLock.Dispose()
}
