$ErrorActionPreference = 'Stop'
$root = 'D:\sases'
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backup = Join-Path $root ("backup-before-f15-" + $stamp)
$zip = Join-Path $env:TEMP 'sases-server-20261224.f15.zip'
$extract = Join-Path $env:TEMP ("sases-f15-" + $stamp)

Write-Output "ROOT=$root"
Write-Output "BACKUP=$backup"
New-Item -ItemType Directory -Force -Path $backup | Out-Null

$python = Join-Path $root 'python-embed\python.exe'
$db = Join-Path $root 'users.db'
if (Test-Path $db) {
    $backupDb = Join-Path $backup 'users.db'
    & $python -c "import sqlite3; s=sqlite3.connect(r'$db'); d=sqlite3.connect(r'$backupDb'); s.backup(d); d.close(); s.close()"
}
foreach ($name in @('.env', 'client_version.json', 'app_full.py', 'boot_launcher.py', 'requirements.txt')) {
    $p = Join-Path $root $name
    if (Test-Path $p) { Copy-Item -Path $p -Destination (Join-Path $backup $name) -Force }
}
foreach ($dir in @('core', 'scripts', 'agi', 'wireguard', 'harness_modules')) {
    $p = Join-Path $root $dir
    if (Test-Path $p) { Copy-Item -Path $p -Destination (Join-Path $backup $dir) -Recurse -Force }
}

$url = 'http://127.0.0.1:8001/static/downloads/sases-server-20261224.f15.zip'
Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
$hash = (Get-FileHash -Algorithm SHA256 -Path $zip).Hash.ToLower()
if ($hash -ne 'b80cf334cd2b290516ab90350f1803f107f26cf5f9c12bcecc6c447902956b29') {
    throw "package hash mismatch: $hash"
}
Expand-Archive -Path $zip -DestinationPath $extract -Force

for ($pass = 0; $pass -lt 3; $pass++) {
    $targets = Get-CimInstance Win32_Process | Where-Object {
        $_.ProcessId -ne $PID -and $_.Name -notmatch 'powershell' -and (
            ($_.Name -ieq 'python.exe' -and $_.CommandLine -like '*D:\sases*') -or
            ($_.Name -like '*SASES*' -and $_.CommandLine -like '*D:\sases*')
        )
    }
    foreach ($t in $targets) {
        Stop-Process -Id $t.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 2
}

Copy-Item -Path (Join-Path $extract '*') -Destination $root -Recurse -Force

$bat = Get-ChildItem -Path $root -Filter '*.bat' | Where-Object { $_.Name -like '*SASES*' } | Select-Object -First 1
if (-not $bat) { throw 'SASES startup bat not found' }
Start-Process -FilePath $bat.FullName -WorkingDirectory $root

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8001/health' -TimeoutSec 3
        if ($response.StatusCode -eq 200) { $ready = $true; break }
    } catch { }
    Start-Sleep -Seconds 2
}
if (-not $ready) {
    Write-Output 'UPGRADE_HEALTH_FAILED'
    exit 1
}

$version = Invoke-RestMethod -UseBasicParsing -Uri 'http://127.0.0.1:8001/version'
Write-Output ('UPGRADE_OK version=' + ($version | ConvertTo-Json -Compress))
