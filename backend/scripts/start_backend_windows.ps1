param(
  [int]$Port = 8001,
  [string]$Python = "python",
  [int]$TimeoutSeconds = 45
)

$ErrorActionPreference = "Stop"

$backendDir = Split-Path -Parent $PSScriptRoot
$repoRoot = Split-Path -Parent $backendDir
$runDir = Join-Path $repoRoot "verification_output"
$stdoutPath = Join-Path $runDir "backend_windows.stdout.log"
$stderrPath = Join-Path $runDir "backend_windows.stderr.log"
$pidPath = Join-Path $runDir "backend_windows.pid"

if (-not (Test-Path $runDir)) {
  New-Item -ItemType Directory -Path $runDir -Force | Out-Null
}

# Stop a previous instance. The recorded PID may be the WMI cmd.exe wrapper,
# so resolve the real listener by port as the authoritative source.
$stalePids = @()
if (Test-Path $pidPath) {
  $previousPid = 0
  if ([int]::TryParse((Get-Content $pidPath -Raw).Trim(), [ref]$previousPid)) {
    $stalePids += $previousPid
  }
}
$listener = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
  Select-Object -First 1
if ($listener) { $stalePids += $listener.OwningProcess }
foreach ($stalePid in ($stalePids | Select-Object -Unique)) {
  $process = Get-CimInstance Win32_Process -Filter "ProcessId=$stalePid" -ErrorAction SilentlyContinue
  if ($process -and $process.CommandLine -match 'uvicorn main:app') {
    Stop-Process -Id $stalePid -Force -ErrorAction SilentlyContinue
  }
}

# WMI process creation spawns through the service, outside the calling shell's
# job object. Start-Process children are killed when the agent shell exits.
$arguments = "-m uvicorn main:app --host 127.0.0.1 --port $Port --log-level info"
$commandLine = 'cmd.exe /d /s /c ""{0}" {1} >> "{2}" 2>&1"' -f $Python, $arguments, $stderrPath
$created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
  CommandLine = $commandLine
  CurrentDirectory = $backendDir
}
if ($created.ReturnValue -ne 0 -or -not $created.ProcessId) {
  throw "WMI process creation failed (return=$($created.ReturnValue))"
}
Set-Content -Path $pidPath -Value $created.ProcessId

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$healthy = $false
while ((Get-Date) -lt $deadline) {
  $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($created.ProcessId)" -ErrorAction SilentlyContinue
  if (-not $process) {
    throw "backend process exited before health check; see $stderrPath"
  }
  try {
    $response = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 3 -UseBasicParsing
    if ($response.StatusCode -eq 200) {
      $healthy = $true
      break
    }
  } catch {
    Start-Sleep -Milliseconds 500
  }
}

if (-not $healthy) {
  throw "backend health check did not pass within $TimeoutSeconds seconds; see $stderrPath"
}

$listenerPid = (Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen |
  Select-Object -First 1).OwningProcess
if (-not $listenerPid) {
  throw "backend is healthy but no listener was found on port $Port"
}
Set-Content -Path $pidPath -Value $listenerPid

$markerPath = Join-Path $runDir "stack.json"
$marker = [ordered]@{
  health_url = "http://127.0.0.1:$Port/health"
  backend_pid = $listenerPid
  launcher = "wmi"
  detached = $true
  consumer = "windows"
  started_at = (Get-Date).ToUniversalTime().ToString("o")
}
$marker | ConvertTo-Json | Set-Content -Path $markerPath

Write-Output "BACKEND_HEALTH_HTTP=200"
Write-Output "BACKEND_PID=$($created.ProcessId)"
