[CmdletBinding()]
param(
    [ValidateSet('capture', 'auto', 'stop', 'status')][string] $Action = 'capture',
    [ValidateRange(1024, 65535)][int] $Port = 8801,
    [string[]] $Characters = @(),
    [ValidateRange(640, 2560)][int] $Width = 1600,
    [ValidateRange(360, 1440)][int] $Height = 900,
    [ValidateRange(0, 1)][double] $Foliage = 0.4,
    [ValidateRange(15, 300)][int] $Every = 30
)

# Calls only the viewer's offscreen renderer. It never starts a game client,
# browser, world, character session, or window.
$ErrorActionPreference = 'Stop'
$baseUri = "http://127.0.0.1:$Port"
if ($Action -eq 'status') {
    Invoke-RestMethod "$baseUri/api/captures" -TimeoutSec 15 | ConvertTo-Json -Depth 12
    return
}
$settings = @{ characters = @($Characters); width = $Width; height = $Height; foliage = $Foliage }
$endpoint = '/api/captures'
$body = $settings
if ($Action -eq 'auto') {
    $endpoint += '/auto'
    $body = @{ enabled = $true; interval = $Every; settings = $settings }
} elseif ($Action -eq 'stop') {
    $endpoint += '/stop'
    $body = @{}
}
$headers = @{ 'X-Leeroy-Command' = '1'; Origin = $baseUri }
Invoke-RestMethod "$baseUri$endpoint" -Method Post -ContentType 'application/json' -Headers $headers `
    -Body ($body | ConvertTo-Json -Depth 5 -Compress) -TimeoutSec 100 | ConvertTo-Json -Depth 12
