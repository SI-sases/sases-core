param(
  [string]$OldRoot = 'D:\sases-final88',
  [string]$NewRoot = 'D:\sases-final90',
  [string]$PackageUrl = 'https://vessel-goal-diamonds-blowing.trycloudflare.com/static/downloads/sases-client-20261212-final90.zip',
  [string]$Sha256 = 'cc80a5614777407aabd6a7696961ca5c48df8ee00aea7d27d8c904e01835a5c7'
)
$ErrorActionPreference = 'Stop'
$zip = 'D:\sases-final90.zip'
if (Test-Path $NewRoot) { Remove-Item $NewRoot -Recurse -Force }
Invoke-WebRequest -Uri $PackageUrl -OutFile $zip -UseBasicParsing
$actual = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $Sha256.ToLower()) { throw "sha256 mismatch: $actual" }
Expand-Archive -Path $zip -DestinationPath $NewRoot -Force
foreach($i in 'users.db','.env','data','uploads','client_config.json','outbox') {
  if (Test-Path "$OldRoot\$i") { Copy-Item "$OldRoot\$i" "$NewRoot\$i" -Recurse -Force }
}
$swap = 'D:\sases-swap90.ps1'
@'
param($old,$new)
Start-Sleep -Seconds 3
Get-Process python,pythonw -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
$exe = Get-ChildItem $new -Filter '*.exe' | Select-Object -First 1
Start-Process $exe.FullName
'@ | Set-Content $swap -Encoding UTF8
Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',$swap,'-old',$OldRoot,'-new',$NewRoot -WindowStyle Hidden
"staged $NewRoot"

