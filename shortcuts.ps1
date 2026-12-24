# Creates the VoiceBar shortcuts: Desktop, Start menu, and Startup folder (starts
# hidden at every sign-in). -Remove deletes them. Desktop and Start menu open the launcher
# (VoiceBar.exe) when it's there.
param([switch]$Remove)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$targets = @(
    (Join-Path ([Environment]::GetFolderPath('Startup')) 'VoiceBar.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'VoiceBar.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'VoiceBar.lnk')
)

if (-not $Remove) {
    & (Join-Path $here '.venv\Scripts\python.exe') (Join-Path $here 'shortcuts.py')
    exit $LASTEXITCODE
}
foreach ($path in $targets) {
    Remove-Item -LiteralPath $path -ErrorAction SilentlyContinue
    Write-Host "Removed: $path"
}
