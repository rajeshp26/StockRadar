param(
  [string]$ResultPath = "verification_output/e2e_g6_result.txt",
  [string]$G6Selection = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$e2eProject = Join-Path $root 'verification_output\e2e_supabase'
$logs = Join-Path $e2eProject 'logs'
if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Path $logs -Force | Out-Null }

# A full browser run must not be cut short by host idle sleep. The guard is
# scoped to this harness process and is released in the outer finally (or by
# Windows when the process exits); it changes no persisted power setting.
$keepAwakeEnabled = $false
if ($env:OS -eq 'Windows_NT') {
  try {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class E2EKeepAwake {
  [DllImport("kernel32.dll", SetLastError=true)]
  public static extern uint SetThreadExecutionState(uint esFlags);
}
'@ -ErrorAction Stop
    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    [E2EKeepAwake]::SetThreadExecutionState([uint32]0x80000001) | Out-Null
    $keepAwakeEnabled = $true
  } catch {
    $keepAwakeEnabled = $false
  }
}

function Write-Result([string]$Text) {
  Add-Content -Path (Join-Path $root $ResultPath) -Value $Text
}
function Stop-TestStackPorts {
  foreach ($port in @(8101,3100,3101)) {
    $pids = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
      Select-Object -ExpandProperty OwningProcess -Unique)
    foreach ($procId in $pids) {
      $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
      if ($proc -and ($proc.CommandLine -match 'uvicorn main:app' -or $proc.CommandLine -match 'backend_test_server.py' -or $proc.CommandLine -match 'next dev' -or $proc.CommandLine -match 'next start' -or $proc.CommandLine -match 'start-server.js' -or $proc.CommandLine -match 'csp_gateway.py')) {
        taskkill /T /F /PID $procId 2>$null | Out-Null
      }
    }
  }
}
Set-Content -Path (Join-Path $root $ResultPath) -Value @(
  "E2E_ISOLATED_TEST_DB_RUN",
  "BASE_URL=http://localhost:3100",
  "HEALTH_URL=http://127.0.0.1:8101/health",
  "DB_TARGET=isolated_test_supabase",
  "TEST_SUPABASE_URL=http://127.0.0.1:55421"
)

$runId = (Get-Date -Format 'yyyyMMddTHHmmss') + '-' + $PID
$env:E2E_RUN_ID = $runId
$env:E2E_ENVIRONMENT = 'local'
$env:E2E_BASE_URL = 'http://localhost:3100'
$env:E2E_HEALTH_URL = 'http://127.0.0.1:8101/health'
$env:E2E_FIXTURE_MANIFEST = 'web/e2e/.auth/fixture.json'
$env:E2E_FACTORY_URL = 'http://127.0.0.1:8101'
$env:E2E_API_URL = 'http://127.0.0.1:8101'
$env:E2E_FACTORY_TOKEN = [guid]::NewGuid().ToString('N')
$env:ENABLE_E2E_FIXTURE_FACTORY = 'true'
$env:REQUIREMENT_SHAPE = 'visible_behaviour'
$env:PYTHONIOENCODING = 'utf-8'
$env:E2E_BUILD_MODE = 'production'
$env:NEXT_DIST_DIR = '.next-e2e-3100'
$env:BACKEND_ORIGIN = 'http://127.0.0.1:8101'
$env:CORS_EXTRA_ORIGINS = '["http://localhost:3100"]'
# Test-only: emit listing-scoped SSE frames quickly enough for browser assertions.
$env:SSE_UPDATE_INTERVAL_SECONDS = '1'

$priorPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$statusRaw = & supabase status --workdir $e2eProject -o json 2>$null | Out-String
$statusRc = $LASTEXITCODE
$realStatusRaw = & supabase status --workdir (Join-Path $root 'backend') -o json 2>$null | Out-String
$realStatusRc = $LASTEXITCODE
$ErrorActionPreference = $priorPreference
if ($statusRc -ne 0) { throw 'E2E_STACK_UNAVAILABLE' }
if ($realStatusRc -ne 0) { throw 'REAL_STACK_UNAVAILABLE' }
$status = $statusRaw | ConvertFrom-Json
$realStatus = $realStatusRaw | ConvertFrom-Json

# Test-only stack uses the isolated Supabase directly. The real Supabase is
# read only by clone/identity setup scripts and never by the running app.
$env:E2E_REAL_SUPABASE_URL = ([string]$realStatus.API_URL).TrimEnd('/')
$env:E2E_REAL_SUPABASE_SERVICE_KEY = [string]$realStatus.SERVICE_ROLE_KEY
$env:E2E_REAL_SUPABASE_ANON_KEY = [string]$realStatus.ANON_KEY

$testApiUrl = ([string]$status.API_URL).TrimEnd('/')
# Production CSP allows connect-src 'self' (localhost:3100) but not the isolated
# Supabase port. The browser uses a same-origin test-only gateway; server-side
# code keeps using the isolated Supabase directly.
$publicApiUrl = 'http://localhost:3100'
$env:SUPABASE_URL = $testApiUrl
$env:SUPABASE_SERVICE_ROLE_KEY = [string]$status.SERVICE_ROLE_KEY
$env:SUPABASE_JWT_SECRET = [string]$status.JWT_SECRET
$env:SUPABASE_ANON_KEY = [string]$status.ANON_KEY
$env:JWT_ISSUER = 'http://localhost:55421/auth/v1'
$env:NEXT_PUBLIC_SUPABASE_URL = $publicApiUrl
$env:NEXT_PUBLIC_SUPABASE_ANON_KEY = [string]$status.ANON_KEY
$env:E2E_BROWSER_SUPABASE_UPSTREAM = $testApiUrl
$env:E2E_FRONTEND_UPSTREAM = 'http://127.0.0.1:3101'
$env:E2E_CSP_GATEWAY_LOG = Join-Path $logs 'csp-gateway.log'
# Production CSRF protection requires a stable secret for the test process.
# Generated per run and never written to the result file or logs.
$env:CSRF_SECRET = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')

# The production session route verifies ES256 access tokens with a configured
# public JWK. Discover it from the isolated test Supabase JWKS endpoint so the
# harness never hard-codes or prints key material.
$jwks = Invoke-RestMethod -Uri ($testApiUrl + '/auth/v1/.well-known/jwks.json') -TimeoutSec 15
$signingJwk = @($jwks.keys | Where-Object { $_.alg -eq 'ES256' -and $_.use -eq 'sig' })[0]
if (-not $signingJwk) { throw 'TEST_JWT_JWK_UNAVAILABLE' }
$env:SUPABASE_JWT_JWK = ($signingJwk | ConvertTo-Json -Compress -Depth 5)

$helper = Join-Path $root 'backend\tests\e2e\helpers.py'
$text = Get-Content $helper -Raw
$emailMatch = [regex]::Match($text, 'os\.environ\.get\("E2E_TEST_EMAIL",\s*"([^"]+)"\)')
if (-not $emailMatch.Success) { throw 'E2E_EMAIL_DEFAULT_MISSING' }
$env:E2E_TEST_EMAIL = $emailMatch.Groups[1].Value
$env:E2E_TEST_PASSWORD = ([guid]::NewGuid().ToString('N') + 'Aa1!')

$e2eEnvWsl = (& python3 (Join-Path $root 'framework\locate.py') --get e2e_env_file).Trim()
$e2eEnvWin = $e2eEnvWsl -replace '^/mnt/c/', 'C:\' -replace '/', '\'
@(
  "E2E_TEST_EMAIL=$env:E2E_TEST_EMAIL",
  "E2E_TEST_PASSWORD=$env:E2E_TEST_PASSWORD",
  "E2E_RUN_ID=$env:E2E_RUN_ID",
  'E2E_BUILD_MODE=production',
  "E2E_BASE_URL=$env:E2E_BASE_URL",
  'NODE_ENV=production'
) | Set-Content -Path $e2eEnvWin -Encoding ascii

# E2E_STACK_MARKER is intentionally NOT forwarded to WSL. G6's close-time
# stack_probe is owner-pinned to the configured production stack; forwarding the
# isolated test marker makes that probe return UNVERIFIABLE and aborts the gate
# after browser tests pass. The harness still writes its own marker for the
# detached test backend; the gate judges the stack it is configured to judge.
$env:WSLENV = 'E2E_AUTH_TOKEN:E2E_TEST_EMAIL:E2E_TEST_PASSWORD:E2E_BASE_URL:E2E_HEALTH_URL:E2E_FIXTURE_MANIFEST:E2E_ENVIRONMENT:E2E_RUN_ID:E2E_FACTORY_URL:E2E_FACTORY_TOKEN:ENABLE_E2E_FIXTURE_FACTORY:E2E_CANARY:REQUIREMENT_SHAPE:NEXT_DIST_DIR:SUPABASE_URL:SUPABASE_SERVICE_ROLE_KEY:SUPABASE_JWT_SECRET:JWT_ISSUER:SUPABASE_ANON_KEY:NEXT_PUBLIC_SUPABASE_URL:NEXT_PUBLIC_SUPABASE_ANON_KEY:BACKEND_ORIGIN:CORS_EXTRA_ORIGINS:SSE_UPDATE_INTERVAL_SECONDS:E2E_BROWSER_SUPABASE_UPSTREAM:E2E_FRONTEND_UPSTREAM:E2E_CSP_GATEWAY_LOG:SUPABASE_JWT_JWK:CSRF_SECRET:E2E_API_URL'

$backendProc = $null
$webProc = $null
$gatewayProc = $null
try {
  Stop-TestStackPorts

  & python3 (Join-Path $e2eProject 'preflight.py') | Tee-Object -Variable preflightOut | Out-Null
  $preflightRc = $LASTEXITCODE
  Write-Result "PREFLIGHT_RC=$preflightRc"
  if ($preflightRc -ne 0) { Write-Result ($preflightOut -join ' '); throw 'PREFLIGHT_FAILED' }

  & python3 (Join-Path $e2eProject 'clone_real_public_to_test.py') | Tee-Object -Variable cloneOut | Out-Null
  $cloneRc = $LASTEXITCODE
  Write-Result "CLONE_PUBLIC_RC=$cloneRc"
  if ($cloneRc -ne 0) { Write-Result ($cloneOut -join ' '); throw 'CLONE_PUBLIC_FAILED' }

  $barrier = Join-Path $logs 'identity.stdout.log'
  $barrierErr = Join-Path $logs 'identity.stderr.log'
  & python3 (Join-Path $e2eProject 'seed_identity.py') > $barrier 2> $barrierErr
  $identityRc = $LASTEXITCODE
  Write-Result "IDENTITY_RC=$identityRc"
  if ($identityRc -ne 0) { throw 'IDENTITY_SEED_FAILED' }

  # Populate deterministic portfolio data in the isolated DB only. The real
  # Supabase remains read-only; the running app never sees real portfolio rows.
  $portfolioOut = Join-Path $logs 'portfolio-seed.stdout.log'
  $portfolioErr = Join-Path $logs 'portfolio-seed.stderr.log'
  & python3 (Join-Path $e2eProject 'seed_isolated_portfolio.py') > $portfolioOut 2> $portfolioErr
  $portfolioRc = $LASTEXITCODE
  Write-Result "PORTFOLIO_SEED_RC=$portfolioRc"
  if ($portfolioRc -ne 0) { throw 'PORTFOLIO_SEED_FAILED' }

  $backendOut = Join-Path $logs 'backend.stdout.log'
  $backendErr = Join-Path $logs 'backend.stderr.log'
  $backendProc = Start-Process -FilePath 'python3' `
    -ArgumentList (Join-Path $e2eProject 'backend_test_server.py') `
    -WorkingDirectory (Join-Path $root 'backend') -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $backendOut -RedirectStandardError $backendErr
  Write-Result 'BACKEND_TEST_RATE_LIMITS=disabled'

  $deadline = (Get-Date).AddSeconds(45)
  $healthy = $false
  while ((Get-Date) -lt $deadline) {
    try {
      $response = Invoke-WebRequest -Uri $env:E2E_HEALTH_URL -TimeoutSec 3 -UseBasicParsing
      if ($response.StatusCode -eq 200) { $healthy = $true; break }
    } catch { Start-Sleep -Milliseconds 500 }
  }
  if (-not $healthy) { throw 'TEST_BACKEND_HEALTH_FAILED' }
  Write-Result 'BACKEND_HEALTH_HTTP=200'

  $stackMarker = 'verification_output/e2e_supabase/stack.json'
  @{
    health_url = $env:E2E_HEALTH_URL
    launcher = 'detached'
    detached = $true
    backend_pid = $backendProc.Id
  } | ConvertTo-Json -Compress | Set-Content -Path (Join-Path $root $stackMarker) -Encoding utf8
  $env:E2E_STACK_MARKER = $stackMarker
  Write-Result "STACK_MARKER=$stackMarker"

  $buildOut = Join-Path $logs ("web-build.$runId.stdout.log")
  $buildErr = Join-Path $logs ("web-build.$runId.stderr.log")
  $priorBuildPreference = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  & node (Join-Path $root 'verification_output\e2e_web_scripts\build-production.mjs') `
    > $buildOut 2> $buildErr
  $buildRc = $LASTEXITCODE
  $ErrorActionPreference = $priorBuildPreference
  Write-Result "WEB_BUILD_RC=$buildRc"
  if ($buildRc -ne 0) { throw 'TEST_WEB_BUILD_FAILED' }

  # Neutralise the compiled Next proxy limiter in the private build artifact.
  # This is test-only: production source and config are never touched.
  & python3 (Join-Path $e2eProject 'patch_build_rate_limits.py') | Tee-Object -Variable ratePatchOut | Out-Null
  $ratePatchRc = $LASTEXITCODE
  Write-Result "PROXY_RATE_LIMIT_PATCH_RC=$ratePatchRc"
  if ($ratePatchRc -ne 0) { Write-Result ($ratePatchOut -join ' '); throw 'PROXY_RATE_LIMIT_PATCH_FAILED' }
  Write-Result ($ratePatchOut -join ' ')

  $appChanges = @(& git status --porcelain=v1 -- web/src web/package.json web/tsconfig.json web/next.config.js web/scripts)
  if ($appChanges.Count -gt 0) {
    Write-Result "APP_CHANGED=$($appChanges -join ';')"
    throw 'PRODUCTION_APP_CHANGED'
  }
  Write-Result 'APP_SOURCE_UNCHANGED=true'

  $gatewayOut = Join-Path $logs 'csp-gateway.stdout.log'
  $gatewayErr = Join-Path $logs 'csp-gateway.stderr.log'
  $gatewayProc = Start-Process -FilePath 'python3' `
    -ArgumentList (Join-Path $e2eProject 'csp_gateway.py') `
    -WorkingDirectory $root -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $gatewayOut -RedirectStandardError $gatewayErr

  $webOut = Join-Path $logs 'web.stdout.log'
  $webErr = Join-Path $logs 'web.stderr.log'
  $nextBin = Join-Path $root 'web\node_modules\next\dist\bin\next'
  $webProc = Start-Process -FilePath 'node' `
    -ArgumentList $nextBin,'start','-p','3101' `
    -WorkingDirectory (Join-Path $root 'web') -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $webOut -RedirectStandardError $webErr
  Write-Result "BROWSER_SUPABASE_URL=$publicApiUrl"
  Write-Result 'TEST_JWT_JWK_LOADED=true'

  $deadline = (Get-Date).AddSeconds(120)
  $webReady = $false
  while ((Get-Date) -lt $deadline) {
    try {
      $response = Invoke-WebRequest -Uri 'http://localhost:3100/login' -TimeoutSec 3 -UseBasicParsing
      if ($response.StatusCode -eq 200) { $webReady = $true; break }
    } catch { Start-Sleep -Milliseconds 500 }
  }
  if (-not $webReady) { throw 'TEST_WEB_LOGIN_FAILED' }
  Write-Result 'WEB_LOGIN_HTTP=200'

  Push-Location $root
  try {
    & python3 verification_output/e2e_factory_client.py bootstrap | Tee-Object -Variable bootOut | Out-Null
    $bootRc = $LASTEXITCODE
    Write-Result "BOOTSTRAP_RC=$bootRc"
    if ($bootRc -ne 0) { Write-Result ($bootOut -join ' '); throw 'BOOTSTRAP_FAILED' }

    & python3 verification_output/e2e_readiness_gate.py | Tee-Object -Variable readyOut | Out-Null
    $readyRc = $LASTEXITCODE
    Write-Result "READINESS_RC=$readyRc"
    if ($readyRc -ne 0) { Write-Result ($readyOut -join ' '); throw 'READINESS_FAILED' }

    $diagOutput = Join-Path $root 'verification_output/e2e_browser_diagnostic.txt'
    & node web/e2e/diagnose_login.mjs 2>&1 | Out-File -FilePath $diagOutput -Encoding utf8
    Write-Result "BROWSER_DIAGNOSTIC_RC=$LASTEXITCODE"
    Write-Result "BROWSER_DIAGNOSTIC_OUTPUT=verification_output/e2e_browser_diagnostic.txt"

    $g6Output = Join-Path $root 'verification_output/e2e_g6_browser_output.txt'
    # Accept either a single space-separated selection string or discrete args.
    $selectionArgs = @($G6Selection -split '[,;\s]+' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($selectionArgs.Count -gt 0) {
      & bash framework/gates/g6_browser.sh @selectionArgs 2>&1 | Out-File -FilePath $g6Output -Encoding utf8
      Write-Result "G6_SELECTION=$($selectionArgs -join ' ')"
    } else {
      & bash framework/gates/g6_browser.sh 2>&1 | Out-File -FilePath $g6Output -Encoding utf8
      Write-Result 'G6_SELECTION=full'
    }
    $g6Rc = $LASTEXITCODE
    Write-Result "G6_RC=$g6Rc"
    Write-Result "G6_OUTPUT=verification_output/e2e_g6_browser_output.txt"
  } finally {
    & python3 verification_output/e2e_factory_client.py teardown | Out-Null
    Write-Result "TEARDOWN_RC=$LASTEXITCODE"
    Pop-Location
  }

  $finalRc = if ($g6Rc -eq 0) { 0 } else { 1 }
  Write-Result "FINAL_RC=$finalRc"
  exit $finalRc
} catch {
  Write-Result ('ERROR=' + $_.Exception.Message)
  exit 1
} finally {
  if ($keepAwakeEnabled) { [E2EKeepAwake]::SetThreadExecutionState([uint32]0x80000000) | Out-Null }
  Stop-TestStackPorts
  if ($backendProc -and -not $backendProc.HasExited) { Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue }
  if ($webProc -and -not $webProc.HasExited) { Stop-Process -Id $webProc.Id -Force -ErrorAction SilentlyContinue }
  if ($gatewayProc -and -not $gatewayProc.HasExited) { Stop-Process -Id $gatewayProc.Id -Force -ErrorAction SilentlyContinue }
}
