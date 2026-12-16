$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    $basePython = (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Source)
    if (-not $basePython) { throw '找不到 python.exe，请安装 Python 3.11+ 并放入 PATH。' }
    & $basePython -m venv (Join-Path $root '.venv')
    if ($LASTEXITCODE -ne 0) { throw '创建 Python 虚拟环境失败。' }
}
& $python -m pip install -r (Join-Path $root 'backend\requirements.txt')
if ($LASTEXITCODE -ne 0) { throw '安装后端依赖失败。' }
& $python (Join-Path $root 'scripts\generate_demo.py')
if ($LASTEXITCODE -ne 0) { throw '生成模拟样例失败。' }
if (-not (Test-Path (Join-Path $root 'data\changes\registry.json'))) {
    & $python (Join-Path $root 'scripts\generate_change_demo_data.py')
    if ($LASTEXITCODE -ne 0) { throw '生成首屏合成工位数据失败。' }
}
Write-Host '后端环境与模拟资产已就绪。' -ForegroundColor Green
