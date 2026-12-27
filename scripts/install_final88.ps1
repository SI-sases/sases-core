param(
  [string]$OldRoot = 'D:\sases-final86',
  [string]$NewRoot = 'D:\sases-final88',
  [string]$PackageUrl = 'https://vessel-goal-diamonds-blowing.trycloudflare.com/static/downloads/sases-client-20261212-final88.zip',
  [string]$Sha256 = 'd25d5e95cf03f976854b74849389f1e81dc8083066076ea7720cf1dec58de7cc'
)
$ErrorActionPreference = 'Stop'
$zip = 'D:\sases-final88.zip'
if (Test-Path $NewRoot) { Remove-Item $NewRoot -Recurse -Force }
Invoke-WebRequest -Uri $PackageUrl -OutFile $zip -UseBasicParsing
$actual = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $Sha256.ToLower()) { throw "sha256 mismatch: $actual" }
Expand-Archive -Path $zip -DestinationPath $NewRoot -Force
foreach($i in 'users.db','.env','data','uploads','client_config.json','outbox') {
  if (Test-Path "$OldRoot\$i") { Copy-Item "$OldRoot\$i" "$NewRoot\$i" -Recurse -Force }
}
$swap = 'D:\sases-swap87.ps1'
@'
param($old,$new)
Start-Sleep -Seconds 3
Get-Process python,pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$old*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
Start-Process "$new\SASES启动器.exe"
'@ | Set-Content $swap -Encoding UTF8
Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',$swap,'-old',$OldRoot,'-new',$NewRoot -WindowStyle Hidden
"staged $NewRoot"
