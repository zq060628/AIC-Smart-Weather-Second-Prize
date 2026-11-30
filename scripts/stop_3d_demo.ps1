$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PidFile = Join-Path $Root ".run/3d_demo_pids.json"
if (Test-Path $PidFile) {
  $Processes = Get-Content $PidFile -Raw | ConvertFrom-Json
  @($Processes.api_pid, $Processes.web_pid) | ForEach-Object {
    $Process = Get-Process -Id $_ -ErrorAction SilentlyContinue
    if ($Process) { Stop-Process -Id $_ -Force }
  }
  Remove-Item -LiteralPath $PidFile
}
