#!/usr/bin/env pwsh
# Rebuild the shared browser bundle used by desktop and mobile app.html.
# Usage: pwsh scripts/build_frontend.ps1
# Optional overrides: $env:SASES_NODE_EXE, $env:SASES_PNPM_JS
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$node = $env:SASES_NODE_EXE
if (-not $node) {
  $cmd = Get-Command node.exe -ErrorAction SilentlyContinue
  if ($cmd) { $node = $cmd.Source }
}
if (-not $node) {
  $fallback = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe'
  if (Test-Path $fallback) { $node = $fallback }
}
if (-not $node -or -not (Test-Path $node)) {
  throw 'node.exe not found; set SASES_NODE_EXE or put node on PATH.'
}
$env:PATH = (Split-Path -Parent $node) + ';' + $env:PATH

$pnpm = $env:SASES_PNPM_JS
if (-not $pnpm) {
  $fallbackPnpm = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\pnpm\bin\pnpm.mjs'
  if (Test-Path $fallbackPnpm) { $pnpm = $fallbackPnpm }
}
if (-not $pnpm -or -not (Test-Path $pnpm)) {
  throw 'pnpm.mjs not found; set SASES_PNPM_JS.'
}

Push-Location $root
try {
  & $node $pnpm dlx esbuild@0.25.0 static\modules\main.js --bundle --format=iife --minify --platform=browser --outfile=static\dist\app.min.js
  if ($LASTEXITCODE -ne 0) { throw "esbuild failed with exit code $LASTEXITCODE" }
} finally {
  Pop-Location
}
