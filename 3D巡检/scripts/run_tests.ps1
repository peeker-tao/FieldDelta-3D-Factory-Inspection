$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:npm_config_cache = Join-Path $root '.npm-cache'
if (-not (Test-Path $python)) {
	& (Join-Path $PSScriptRoot 'setup_backend.ps1')
}
& $python -m unittest discover -s (Join-Path $root 'backend\tests') -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
if (-not $npm) { throw '找不到 npm.cmd。' }
& $npm --prefix (Join-Path $root 'frontend') run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
