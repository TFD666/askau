# AskAU one-command start for Windows PowerShell.  Usage:  .\run.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
.\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
if (Test-Path .env) { Get-Content .env | Where-Object { $_ -match '^\s*[A-Z_]+=' } | ForEach-Object {
  $k, $v = $_ -split '=', 2; if ($v) { [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process') } } }
Write-Host "Starting AskAU on http://localhost:8000  (first start downloads the 2.2 GB embedding model once)"
.\.venv\Scripts\python.exe -m uvicorn askau.api:app --host 127.0.0.1 --port 8000
