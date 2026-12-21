# Removes VoiceBar: stops it, deletes its shortcuts, then (if you agree) its folder.
# Claude Code, Python and your Claude sign-in are left alone.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -match [regex]::Escape((Join-Path $here 'voicebar.py')) } |
    ForEach-Object { taskkill /T /F /PID $_.ProcessId | Out-Null }
& (Join-Path $here 'shortcuts.ps1') -Remove
$answer = Read-Host "Also delete the VoiceBar folder ($here), including your recordings and corrections? (y/n)"
if ($answer -match '^y') {
    Set-Location $env:TEMP
    Remove-Item $here -Recurse -Force
    Write-Host 'VoiceBar removed.'
} else {
    Write-Host "Shortcuts removed. The folder is still at $here."
}
