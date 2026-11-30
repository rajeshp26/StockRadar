$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSCommandPath

$files = @(
  'web\scripts\build-production.mjs',
  'web\scripts\check-production-build.mjs',
  'web\scripts\e2e-build-artifact.mjs',
  'web\scripts\e2e-preflight.mjs',
  'web\scripts\start-production.mjs'
)

foreach ($relative in $files) {
  $path = Join-Path $root $relative
  if (Test-Path -LiteralPath $path) {
    Remove-Item -LiteralPath $path -Force
  }
}

Write-Output 'WEB_TEST_SCRIPTS_REMOVED=1'
