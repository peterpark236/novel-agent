$ErrorActionPreference = 'Stop'
$python = 'D:\anaconda3\envs\novel-agent\python.exe'
Set-Location $PSScriptRoot
& $python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
