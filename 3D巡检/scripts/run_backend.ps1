$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
& $python -m uvicorn backend.app.main:app --app-dir $root --host 127.0.0.1 --port 8000 --reload
