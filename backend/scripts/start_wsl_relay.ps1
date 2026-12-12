# start_wsl_relay.ps1
# Publish the WSL backend on Windows loopback (127.0.0.1:8001).
#
# dev-setupfinal.ps1 pins BACKEND_ORIGIN to 127.0.0.1 so the Next proxy does not
# depend on the dynamic WSL IP. That assumes WSL2 localhostForwarding publishes
# the WSL listener on Windows. When it does not, every proxied call gets
# ECONNREFUSED -> 502 while the backend itself is healthy. This script owns the
# Windows loopback port explicitly and forwards to the WSL IP.
#
# The relay is launched with WMI Win32_Process.Create so it is NOT in this
# shell's job object: harness/terminal shutdown cannot take it down.
param(
    [string]$Python = "",
    [int]$Port = 8001,
    [int]$TimeoutSeconds = 30
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot | Split-Path | Split-Path
$rootDir = Join-Path $ProjectRoot "verification_output"
$relayScript = Join-Path $PSScriptRoot "wsl_loopback_relay.py"
$stderrPath = Join-Path $rootDir "wsl_relay.stderr.log"
$pidPath = Join-Path $rootDir "wsl_relay.pid"
$markerPath = Join-Path $rootDir "stack.json"

if (-not (Test-Path $relayScript)) {
    throw "relay script missing: $relayScript"
}
if (-not $Python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "python not found on PATH; pass -Python" }
    $Python = $cmd.Source
}

function Test-Health([string]$Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -TimeoutSec 3 -UseBasicParsing
        return ($response.StatusCode -eq 200)
    } catch { return $false }
}

$loopbackUrl = "http://127.0.0.1:$Port/health"

# Idempotent: a healthy loopback listener already satisfies the contract.
if (Test-Health $loopbackUrl) {
    Write-Output "WSL_RELAY_ALREADY_HEALTHY=true"
    Write-Output "WSL_RELAY_HEALTH_URL=$loopbackUrl"
    exit 0
}

# Resolve the WSL address and require the real backend to be healthy there.
$wslIp = ((wsl -e hostname -I 2>$null) -split '\s+')[0]
if (-not $wslIp) { throw "could not resolve WSL IP" }
$wslUrl = "http://${wslIp}:${Port}/health"
# The caller may start this relay before the foreground uvicorn binds, so wait
# for the real backend rather than failing on a startup race.
$backendDeadline = (Get-Date).AddSeconds($TimeoutSeconds)
while (-not (Test-Health $wslUrl) -and (Get-Date) -lt $backendDeadline) {
    Start-Sleep -Milliseconds 500
}
if (-not (Test-Health $wslUrl)) {
    throw "WSL backend not healthy at $wslUrl within $TimeoutSeconds seconds"
}

# Do not kill an unrelated process. Only replace a relay we started earlier.
$listener = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
  Select-Object -First 1
if ($listener) {
    $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)" -ErrorAction SilentlyContinue
    if (-not $existing -or $existing.CommandLine -notmatch 'wsl_loopback_relay\.py') {
        throw "port $Port is owned by an unrelated process (pid $($listener.OwningProcess)); refusing to replace it"
    }
    Stop-Process -Id $listener.OwningProcess -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
}

$arguments = "`"$Python`" `"$relayScript`" --listen-host 127.0.0.1 --listen-port $Port --target-port $Port"
$created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine = $arguments
}
if ($created.ReturnValue -ne 0) {
    throw "WMI process create failed with return code $($created.ReturnValue)"
}

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$healthy = $false
while ((Get-Date) -lt $deadline) {
    if (Test-Health $loopbackUrl) { $healthy = $true; break }
    Start-Sleep -Milliseconds 500
}
if (-not $healthy) {
    throw "relay did not become healthy at $loopbackUrl within $TimeoutSeconds seconds; see $stderrPath"
}

$relayPid = (Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen |
  Select-Object -First 1).OwningProcess
if (-not $relayPid) { throw "relay is healthy but no listener found on $Port" }
Set-Content -Path $pidPath -Value $relayPid

$marker = [ordered]@{
    health_url = $loopbackUrl
    backend_pid = $relayPid
    launcher = "wsl-relay"
    detached = $true
    consumer = "windows"
    wsl_backend_url = $wslUrl
    started_at = (Get-Date).ToUniversalTime().ToString("o")
}
$marker | ConvertTo-Json | Set-Content -Path $markerPath

Write-Output "WSL_RELAY_HEALTH_HTTP=200"
Write-Output "WSL_RELAY_PID=$relayPid"
Write-Output "WSL_RELAY_TARGET=$wslUrl"
