# Builds installer\setup.exe with the C# compiler built into Windows (.NET Framework 4).
# Usage: powershell -File installer\build.ps1 [-Repo owner/name]
param([string]$Repo)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
if (-not $Repo) { $Repo = (Get-Content (Join-Path $root 'app.json') -Raw | ConvertFrom-Json).repo }
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$fw  = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$src = Join-Path $env:TEMP 'VoiceBarSetup.cs'
(Get-Content (Join-Path $here 'Setup.cs') -Raw).Replace('__REPO__', $Repo) | Set-Content $src -Encoding UTF8
$out = Join-Path $here 'setup.exe'
& $csc /nologo /target:exe /optimize+ "/out:$out" "/win32icon:$(Join-Path $root 'icon.ico')" `
    "/r:$fw\System.IO.Compression.dll" "/r:$fw\System.IO.Compression.FileSystem.dll" $src
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Remove-Item $src
Write-Host "Built $out for $Repo"
