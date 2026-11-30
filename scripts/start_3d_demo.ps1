param([switch]$NoBrowser)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$RunDir = Join-Path $Root ".run"
$LogDir = Join-Path $RunDir "3d_demo_logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$CondaExe = if ($env:CONDA_EXE) { $env:CONDA_EXE } else { "conda" }
$PythonExe = (& $CondaExe run -n set python -c "import sys; print(sys.executable)" | Where-Object { $_.Trim() } | Select-Object -Last 1).Trim()
$NodeExe = (Get-Command node -ErrorAction Stop).Source
$Api = Start-Process -FilePath $PythonExe -ArgumentList @("-m","uvicorn","api.main:app","--host","127.0.0.1","--port","8000") `
  -WorkingDirectory $Root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $LogDir "api.out.log") -RedirectStandardError (Join-Path $LogDir "api.err.log") -PassThru
$Web = Start-Process -FilePath $NodeExe -ArgumentList @("node_modules/vite/bin/vite.js","--host","127.0.0.1","--port","5173","--strictPort") `
  -WorkingDirectory (Join-Path $Root "web3d") -WindowStyle Hidden -RedirectStandardOutput (Join-Path $LogDir "web.out.log") -RedirectStandardError (Join-Path $LogDir "web.err.log") -PassThru

@{ api_pid=$Api.Id; web_pid=$Web.Id; started_at=(Get-Date).ToString("o") } | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $RunDir "3d_demo_pids.json")
Write-Host "AeroWeather API: http://127.0.0.1:8000/docs"
Write-Host "3D Command Center: http://127.0.0.1:5173"
Write-Host "Logs: $LogDir"
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:5173" }
