$script:WindowsToolsRoot = Split-Path -Parent $PSScriptRoot

function Get-WindowsGo {
    param([string] $Root = $script:WindowsToolsRoot)
    $downloaded = Join-Path $Root 'var/local/tools/go/bin/go.exe'
    if (Test-Path -LiteralPath $downloaded -PathType Leaf) { return $downloaded }
    $command = Get-Command go.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    throw 'Go is missing. Install the version in go.work or restore var/local/tools/go/.'
}

function Invoke-WindowsGo {
    param([string[]] $Arguments, [string] $Root = $script:WindowsToolsRoot)
    $goExe = Get-WindowsGo -Root $Root
    $previous = @{ GOOS = $env:GOOS; GOARCH = $env:GOARCH; GOWORK = $env:GOWORK }
    try {
        $hostArch = & $goExe env GOHOSTARCH
        if ($LASTEXITCODE -ne 0) { throw 'Cannot determine the native Go architecture.' }
        $env:GOOS = 'windows'
        $env:GOARCH = $hostArch.Trim()
        $env:GOWORK = Join-Path $Root 'go.work'
        & $goExe @Arguments
        if ($LASTEXITCODE -ne 0) { throw "Go failed (exit $LASTEXITCODE)." }
    } finally {
        $env:GOOS = $previous.GOOS
        $env:GOARCH = $previous.GOARCH
        $env:GOWORK = $previous.GOWORK
    }
}

function Invoke-WindowsPython {
    param([string[]] $Arguments)
    foreach ($name in @('py.exe', 'python.exe', 'python3.exe')) {
        $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue
        if (-not $command) { continue }
        $prefix = @()
        if ($name -eq 'py.exe') { $prefix = @('-3') }
        $prefix += @('-X', 'utf8')
        try {
            & $command.Source @prefix -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>$null
            if ($LASTEXITCODE -ne 0) { continue }
        } catch {
            # Native errors may be terminating when the caller enables
            # PSNativeCommandUseErrorActionPreference. Try the next interpreter.
            continue
        }
        & $command.Source @prefix @Arguments
        if ($LASTEXITCODE -ne 0) { throw "Python failed (exit $LASTEXITCODE)." }
        return
    }
    throw 'Python 3.10 or newer is missing. Install the Windows launcher or add python.exe to PATH.'
}
