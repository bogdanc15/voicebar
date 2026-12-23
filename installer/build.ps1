# Builds installer\VoiceBar.exe (installer and launcher in one) with the C# compiler built
# into Windows (.NET Framework 4). Usage: powershell -File installer\build.ps1 [-Repo owner/name]
param([string]$Repo)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $here
$app = Get-Content (Join-Path $root 'app.json') -Raw | ConvertFrom-Json
if (-not $Repo) { $Repo = $app.repo }
$fw  = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$src = Join-Path $env:TEMP 'VoiceBarLauncher.cs'
$code = [IO.File]::ReadAllText((Join-Path $here 'Launcher.cs'), [Text.Encoding]::UTF8)
[IO.File]::WriteAllText($src, $code.Replace('__REPO__', $Repo).Replace('__VERSION__', $app.version), (New-Object Text.UTF8Encoding $true))
$out = Join-Path $here 'VoiceBar.exe'
& "$fw\csc.exe" /nologo /target:winexe /optimize+ "/out:$out" "/win32icon:$(Join-Path $root 'icon.ico')" `
    "/win32manifest:$(Join-Path $here 'app.manifest')" `
    "/r:$fw\WPF\PresentationFramework.dll" "/r:$fw\WPF\PresentationCore.dll" "/r:$fw\WPF\WindowsBase.dll" "/r:$fw\System.Xaml.dll" `
    "/r:$fw\System.IO.Compression.dll" "/r:$fw\System.IO.Compression.FileSystem.dll" $src
if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
Remove-Item $src
Write-Host "Built $out for $Repo"
