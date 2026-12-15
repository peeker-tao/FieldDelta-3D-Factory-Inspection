$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
if (-not $npm) { throw '找不到 npm.cmd，请安装 Node.js 20+。' }
$env:npm_config_cache = Join-Path $root '.npm-cache'
& $npm --prefix (Join-Path $root 'frontend') ci
if ($LASTEXITCODE -ne 0) { throw '安装前端依赖失败；请检查 Node.js/npm 与网络连接。' }
& $npm --prefix (Join-Path $root 'frontend') audit --omit=dev --audit-level=high
if ($LASTEXITCODE -ne 0) { throw '前端生产依赖安全审计发现高危问题。' }
& $npm --prefix (Join-Path $root 'frontend') run build
if ($LASTEXITCODE -ne 0) { throw '前端生产构建失败。' }
Write-Host '前端依赖与缓存构建已就绪。' -ForegroundColor Green
