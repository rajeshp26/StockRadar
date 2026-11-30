$ErrorActionPreference = 'Stop'

$uvicorn = '"C:\Windows\System32\wsl.exe" -e bash -lc "cd /mnt/c/Project/StockerPro/StockerPro/backend && exec /home/rajesh/venv_stockerpro/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8001 --reload --log-level info > /tmp/stockerpro-uvicorn-restore.log 2>&1"'
$scheduler = '"C:\Windows\System32\wsl.exe" -e bash -lc "cd /mnt/c/Project/StockerPro/StockerPro/backend && exec /home/rajesh/venv_stockerpro/bin/python scheduler_worker.py > /tmp/stockerpro-scheduler-restore.log 2>&1"'

foreach ($line in @($uvicorn, $scheduler)) {
  $created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $line }
  if ($created.ReturnValue -ne 0 -or -not $created.ProcessId) {
    throw "RESTORE_LAUNCH_FAILED=$($created.ReturnValue)"
  }
}

$deadline = (Get-Date).AddSeconds(60)
$healthy = $false
while ((Get-Date) -lt $deadline) {
  try {
    $response = Invoke-WebRequest -Uri 'http://127.0.0.1:8001/health' -TimeoutSec 3 -UseBasicParsing
    if ($response.StatusCode -eq 200) { $healthy = $true; break }
  } catch { Start-Sleep -Milliseconds 500 }
}
if (-not $healthy) { throw 'RESTORE_HEALTH_FAILED' }
Write-Output 'REAL_STACK_RESTORED=1'
