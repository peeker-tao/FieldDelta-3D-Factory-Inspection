$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'setup_backend.ps1')
& (Join-Path $PSScriptRoot 'setup_frontend.ps1')
Write-Host '项目依赖与演示样例全部准备完成。' -ForegroundColor Green
