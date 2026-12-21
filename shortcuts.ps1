# Creates the VoiceBar shortcuts: Desktop, Start menu, and Startup folder (starts
# hidden at every sign-in). -Remove deletes them.
param([switch]$Remove)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$targets = @(
    (Join-Path ([Environment]::GetFolderPath('Startup')) 'VoiceBar.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'VoiceBar.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'VoiceBar.lnk')
)

foreach ($path in $targets) {
    if ($Remove) {
        Remove-Item $path -ErrorAction SilentlyContinue
        Write-Host "Removed: $path"
        continue
    }
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    $lnk.TargetPath       = Join-Path $here '.venv\Scripts\pythonw.exe'
    $lnk.Arguments        = '"' + (Join-Path $here 'voicebar.py') + '"'
    $lnk.WorkingDirectory = $here
    $lnk.IconLocation     = (Join-Path $here 'icon.ico') + ',0'
    $lnk.Description      = 'VoiceBar: hold Ctrl+Space or click the mic and speak'
    $lnk.Save()
    Write-Host "Created: $path"
}
