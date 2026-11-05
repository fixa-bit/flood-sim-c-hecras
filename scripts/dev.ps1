$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Run scripts/setup.ps1 first.' }
$taskTemp = Join-Path $projectRoot 'workspace\temp'
New-Item -ItemType Directory -Path $taskTemp -Force | Out-Null
$env:TEMP = $taskTemp
$env:TMP = $taskTemp
$existingApi = Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue
$apiProcess = $null
if (-not $existingApi) {
  $apiProcess = Start-Process -FilePath $pythonExe -ArgumentList '-m','uvicorn','server.app:app','--host','127.0.0.1','--port','8010' -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru
} else {
  try { $existingHealth = Invoke-RestMethod -Uri 'http://127.0.0.1:8010/api/health' -TimeoutSec 5 } catch { throw 'Port 8010 is occupied by a different service. Choose a free API port in vite.config.ts and this script.' }
  if ($existingHealth.pilot -ne 'nowshera') { throw 'Port 8010 is occupied by a different service.' }
}
# Optional FloodSim 3D app (the "FloodSim 3D" tab embeds it from port 5173).
# Set FLOODSIM_DIR to its folder; by default a sibling checkout is used.
$floodSimDir = if ($env:FLOODSIM_DIR) { $env:FLOODSIM_DIR } else { Join-Path (Split-Path -Parent (Split-Path -Parent $projectRoot)) 'flood simulaTOR\flood simulaTOR' }
$floodSimProcess = $null
if (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue) {
  Write-Host 'FloodSim: port 5173 is already in use; assuming FloodSim is running there.'
} elseif ((Test-Path -LiteralPath (Join-Path $floodSimDir 'package.json')) -and (Test-Path -LiteralPath (Join-Path $floodSimDir 'node_modules'))) {
  $floodSimProcess = Start-Process -FilePath 'npm.cmd' -ArgumentList 'run','dev','--','--host','127.0.0.1','--port','5173','--strictPort' -WorkingDirectory $floodSimDir -WindowStyle Hidden -PassThru
  Write-Host "FloodSim: started from $floodSimDir on http://127.0.0.1:5173"
} else {
  Write-Host "FloodSim: not found at $floodSimDir (or npm install not run there); the FloodSim 3D tab will show how to start it."
}
try { npm run dev -- --host 127.0.0.1 } finally {
  if ($apiProcess -and -not $apiProcess.HasExited) { Stop-Process -Id $apiProcess.Id }
  if ($floodSimProcess -and -not $floodSimProcess.HasExited) { & taskkill.exe /PID $floodSimProcess.Id /T /F | Out-Null }
}
