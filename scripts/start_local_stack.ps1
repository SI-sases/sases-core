# Start the local SASES stack: Edge CDP + local SASES backend.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root "data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "local_stack.log"

function Write-Log($message) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $message"
    Add-Content -Path $log -Value $line -Encoding utf8
    Write-Output $line
}

function Test-LocalPort($port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
}

if (-not (Test-LocalPort 9222)) {
    Write-Log "starting Edge CDP"
    & (Join-Path $PSScriptRoot "start_edge_cdp.ps1")
} else {
    Write-Log "Edge CDP already listening on 9222"
}

# Backend is started by SASES Launcher; this script only prepares Edge CDP.

$python = Join-Path $root "venv312\Scripts\python.exe"
$agiToken = Join-Path $root "data\agi.token"
$fleetToken = Join-Path $root "data\agi.fleet.token"
function Test-ModuleRunning($pattern) {
    return [bool](Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -like 'python*' -and $_.CommandLine -like $pattern
    })
}
if (Test-Path $python) {
    if ((Test-Path $agiToken) -and -not (Test-ModuleRunning '*-m agi.server*')) {
        Write-Log "starting local main-AGI"
        Start-Process -FilePath $python -ArgumentList @('-m','agi.server') -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir 'local_agi_autostart.log') -RedirectStandardError (Join-Path $logDir 'local_agi_autostart.err.log')
    }
    if ((Test-Path $fleetToken) -and -not (Test-ModuleRunning '*-m agi.local_runtime*')) {
        Write-Log "starting local runtime"
        Start-Process -FilePath $python -ArgumentList @('-m','agi.local_runtime','--server','http://127.0.0.1:8099','--token-file','data/agi.fleet.token','--interval','5') -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logDir 'local_runtime_autostart.log') -RedirectStandardError (Join-Path $logDir 'local_runtime_autostart.err.log')
    }
}

Start-Sleep -Seconds 8
$cdp = Test-LocalPort 9222
$sases = Test-LocalPort 8001
Write-Log "cdp=$cdp sases=$sases"
if (-not $cdp) { exit 1 }
