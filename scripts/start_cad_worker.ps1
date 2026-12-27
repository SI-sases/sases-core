# Start the local CadQuery/OpenCASCADE CAD worker for SASES.
# Requires the isolated worker venv at D:\SASES-Tools\cadworker\venv.
$py = 'D:\SASES-Tools\cadworker\venv\Scripts\python.exe'
$worker = Join-Path $PSScriptRoot '..\workers\cad_worker.py'
if (-not (Test-Path -LiteralPath $py)) {
    throw "CadQuery worker venv not found: $py"
}
& $py $worker 8791
