$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
if (-not $npm) { throw '找不到 npm.cmd。请安装 Node.js 20+。' }
Set-Location (Join-Path $root 'frontend')
& $npm run dev -- --host 127.0.0.1
