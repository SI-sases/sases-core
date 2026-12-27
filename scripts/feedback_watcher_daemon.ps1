$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$log = Join-Path $root 'data\feedback_watcher.log'
$python = Join-Path $root 'python312\python.exe'
$watch = Join-Path $root 'scripts\feedback_watch.py'
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null

$mutex = New-Object System.Threading.Mutex($false, 'Local\SASESFeedbackWatcherDaemon')
if (-not $mutex.WaitOne(0)) {
    exit 0
}

try {
    while ($true) {
        if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5242880)) {
            Move-Item -Path $log -Destination ($log + '.1') -Force -ErrorAction SilentlyContinue
        }
        Add-Content -Path $log -Value ("[{0}] daemon launching watcher" -f (Get-Date -Format o))
        & $python $watch --loop --interval 300 *>> $log
        Add-Content -Path $log -Value ("[{0}] watcher exited {1}; restarting in 5s" -f (Get-Date -Format o), $LASTEXITCODE)
        Start-Sleep -Seconds 5
    }
}
finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
