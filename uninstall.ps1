# Removes VoiceBar: stops it, deletes its shortcuts, then (if you agree) its folder.
# It signs VoiceBar out of Claude. Claude Code (with its own sign-in) and Python are left alone.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match [regex]::Escape((Join-Path $here 'voicebar.py')) } |
    ForEach-Object { taskkill /T /F /PID $_.ProcessId | Out-Null }
& (Join-Path $here 'shortcuts.ps1') -Remove
# VoiceBar's own Claude sign-in (Claude Code's own one is left alone)
$own = Join-Path $HOME '.voicebar\claude'
if (Test-Path $own) {
    $claude = Join-Path $HOME '.local\bin\claude.exe'
    if (Test-Path $claude) { $env:CLAUDE_CONFIG_DIR = $own; & $claude auth logout | Out-Null; Remove-Item Env:CLAUDE_CONFIG_DIR }
    Remove-Item $own -Recurse -Force
}
$answer = Read-Host "Also delete the VoiceBar folder ($here), including your recordings and corrections? (y/n)"
if ($answer -match '^y') {
    Set-Location $env:TEMP
    Remove-Item $here -Recurse -Force
    Write-Host 'VoiceBar removed.'
} else {
    Write-Host "Shortcuts removed. The folder is still at $here."
}
