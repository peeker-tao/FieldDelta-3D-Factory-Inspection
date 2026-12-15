$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
if (-not $npm) { throw '找不到 npm.cmd。请先安装 Node.js 20+，然后重新打开 PowerShell。' }
$env:npm_config_cache = Join-Path $root '.npm-cache'
& (Join-Path $PSScriptRoot 'setup_backend.ps1')
& (Join-Path $PSScriptRoot 'setup_frontend.ps1')
$python = Join-Path $root '.venv\Scripts\python.exe'
$backendCommand = "Set-Location '$root'; & '$python' -m uvicorn backend.app.main:app --app-dir '$root' --host 127.0.0.1 --port 8000 --reload"
$frontendCommand = "Set-Location '$root\frontend'; & '$npm' run dev -- --host 127.0.0.1"
Start-Process powershell -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $backendCommand)
Start-Process powershell -ArgumentList @('-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $frontendCommand)
Write-Host '服务已启动：前端 http://localhost:5173  |  API 文档 http://127.0.0.1:8000/docs' -ForegroundColor Green
