$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$env:npm_config_cache = Join-Path $root '.npm-cache'
$dist = Join-Path $root 'frontend\dist'
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { & (Join-Path $PSScriptRoot 'setup_backend.ps1') }
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
if (-not $npm) { throw '找不到 npm.cmd。' }
if (-not (Test-Path (Join-Path $dist 'index.html'))) {
	& (Join-Path $PSScriptRoot 'setup_frontend.ps1')
	& $npm --prefix (Join-Path $root 'frontend') run build
}

function Test-BackendHealth {
	try {
		$response = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 2
		return $response.StatusCode -eq 200
	} catch {
		return $false
	}
}

if (-not (Test-BackendHealth)) {
	Start-Process powershell -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', "Set-Location '$root'; & '$python' -m uvicorn backend.app.main:app --app-dir '$root' --host 127.0.0.1 --port 8000")
}

$healthy = $false
for ($attempt = 0; $attempt -lt 40; $attempt++) {
	Start-Sleep -Milliseconds 500
	if (Test-BackendHealth) { $healthy = $true; break }
}
if (-not $healthy) {
	Write-Host '缓存模式启动失败：后端健康检查 /api/health 未通过（127.0.0.1:8000）。' -ForegroundColor Red
	Write-Host '请检查 8000 端口占用、Python 依赖或查看 uvicorn 终端错误。' -ForegroundColor Red
	exit 1
}
$sceneCheck = $null
try {
	$sceneCheck = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/scene' -TimeoutSec 5
} catch {
	$sceneCheck = $null
}
if ($sceneCheck -and $sceneCheck.StatusCode -ne 200) {
	Write-Host '后端健康检查通过，但 /api/scene 返回错误，请检查场景资产。' -ForegroundColor Yellow
}
Write-Host '缓存模式已启动（单一入口，FastAPI 同时提供构建后前端与 API）：http://127.0.0.1:8000/' -ForegroundColor Green
Write-Host 'API 文档：http://127.0.0.1:8000/docs   健康检查：http://127.0.0.1:8000/api/health' -ForegroundColor Green
Write-Host '前端使用相对路径 /api 与 /data；开发模式仍由 Vite 代理到 8000。' -ForegroundColor DarkGray
