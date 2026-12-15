# 兼容入口：缓存模式已统一为 FastAPI 单一服务入口（http://127.0.0.1:8000/）。
# 保留此脚本仅用于健康检查，不再单独占用 5173 端口提供静态前端。
$ErrorActionPreference = 'Stop'
try {
	$response = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 3
	if ($response.StatusCode -eq 200) {
		Write-Host '缓存模式服务已就绪：http://127.0.0.1:8000/ （无需单独启动 5173 静态服务器）' -ForegroundColor Green
	} else {
		Write-Host "后端健康检查异常：HTTP $($response.StatusCode)" -ForegroundColor Red
		exit 1
	}
} catch {
	Write-Host '后端未启动：请先运行 scripts\run_cached.ps1 或启动 uvicorn（127.0.0.1:8000）。' -ForegroundColor Red
	exit 1
}
