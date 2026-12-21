# VoiceBar setup: run once, or again to repair.
# setup.exe downloads VoiceBar and runs this; you can also double-click "Setup VoiceBar.bat".
# It installs what's missing (Python 3.14, the app's packages, GPU speech libraries if you
# have an NVIDIA card, Claude Code), connects your Claude account, downloads the speech
# model, creates the shortcuts and starts VoiceBar.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
$Host.UI.RawUI.WindowTitle = 'VoiceBar setup'

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Have($cmd) { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Run {  # run a program; stop setup if it fails
    $exe, $rest = $args
    & $exe @rest
    if ($LASTEXITCODE -ne 0) { throw "$exe $rest failed (exit code $LASTEXITCODE)" }
}
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'Machine')
}
function Find-Python {
    $launchers = @("$env:LOCALAPPDATA\Programs\Python\Launcher\py.exe", "$env:WINDIR\py.exe")
    if (Have 'py') { $launchers = @((Get-Command py).Source) + $launchers }
    foreach ($l in $launchers) {
        if (Test-Path $l) {
            $out = cmd /c "`"$l`" -3.14 -c `"import sys; print(sys.executable)`" 2>nul"
            if ($LASTEXITCODE -eq 0 -and $out) { return ($out | Select-Object -First 1).Trim() }
        }
    }
    return $null
}

try {
    # 1. Python 3.14 ---------------------------------------------------------------
    Step 'Python 3.14'
    $py = Find-Python
    if (-not $py) {
        if (-not (Have 'winget')) { throw 'Python 3.14 is needed. Install it from https://www.python.org/downloads/ and run setup again.' }
        Write-Host 'Installing Python 3.14 (winget)...'
        winget install --id Python.Python.3.14 -e --scope user --accept-package-agreements --accept-source-agreements
        Refresh-Path
        $py = Find-Python
        if (-not $py) { throw 'Python 3.14 did not install. Install it from https://www.python.org/downloads/ and run setup again.' }
    }
    Write-Host "Using $py"

    # 2. App environment ------------------------------------------------------------
    Step 'App packages (first time: a few minutes)'
    if (-not (Test-Path '.venv\Scripts\python.exe')) { Run $py -m venv .venv }
    if (-not (Test-Path '.venv\Lib\site-packages\pip')) { Run .venv\Scripts\python.exe -m ensurepip --upgrade }
    Run .venv\Scripts\python.exe -m pip install --upgrade pip --quiet --disable-pip-version-check
    Run .venv\Scripts\python.exe -m pip install -r requirements.txt --quiet --disable-pip-version-check
    if (Have 'nvidia-smi') {
        Write-Host 'NVIDIA graphics card found: adding GPU speech libraries (about 1 GB)...'
        Run .venv\Scripts\python.exe -m pip install -r requirements-gpu.txt --quiet --disable-pip-version-check
    } else {
        Write-Host 'No NVIDIA graphics card: speech recognition will run on the CPU (a bit slower).'
    }

    # 3. Claude Code + your Claude account ------------------------------------------------
    Step 'Claude Code (connects VoiceBar to your Claude subscription)'
    $claude = Join-Path $HOME '.local\bin\claude.exe'
    if (Have 'claude') { $claude = (Get-Command claude).Source }
    if (-not (Test-Path $claude)) {
        Write-Host 'Installing Claude Code (official installer from claude.ai)...'
        Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression
        Refresh-Path
        if (Have 'claude') { $claude = (Get-Command claude).Source }
        if (-not (Test-Path $claude)) { throw 'Claude Code did not install. See https://code.claude.com/docs/en/setup and run setup again.' }
    }
    $status = cmd /c "`"$claude`" auth status 2>nul"
    if (($status -join '') -notmatch '"loggedIn":\s*true') {
        Write-Host ''
        Write-Host 'Sign in with your Claude account. A browser window opens; approve it there.' -ForegroundColor Yellow
        Write-Host '(VoiceBar uses your Claude Pro or Max plan, or a Claude Console account.)' -ForegroundColor Yellow
        & $claude auth login
        $status = cmd /c "`"$claude`" auth status 2>nul"
        if (($status -join '') -notmatch '"loggedIn":\s*true') { throw 'Not signed in to Claude. Run setup again to retry.' }
    }
    Write-Host 'Signed in to Claude.'

    # 4. Windows-MCP and the speech model (downloaded once) -----------------------------
    Step 'Downloading Windows-MCP (lets Claude click and type on your PC)'
    cmd /c "`".venv\Scripts\uvx.exe`" windows-mcp --help >nul 2>nul"
    if ($LASTEXITCODE -ne 0) { throw 'Could not download Windows-MCP. Check your internet connection and run setup again.' }
    Step 'Downloading the speech model (first time: 1-3 GB, a few minutes)'
    Run .venv\Scripts\python.exe -c "import json; from speech import Recognizer; r = Recognizer(json.load(open('config.json', encoding='utf-8-sig'))); print('Speech model ready on the', r.device.upper())"

    # 5. Shortcuts and start ------------------------------------------------------------------
    Step 'Shortcuts (Desktop and start at sign-in)'
    if (-not (Test-Path 'icon.ico')) { Run .venv\Scripts\python.exe make_icon.py }
    Run powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here 'shortcuts.ps1')

    Step 'Starting VoiceBar'
    Start-Process (Join-Path $here '.venv\Scripts\pythonw.exe') -ArgumentList "`"$(Join-Path $here 'voicebar.py')`"" -WorkingDirectory $here
    Write-Host "`nAll done! Look for the bar at the top of your screen and the icon by the clock." -ForegroundColor Green
    Write-Host 'Click the mic (or tap Ctrl+Space), say what you want, and stop talking.'
    Write-Host 'VoiceBar updates itself when a new version is released.'
    exit 0
}
catch {
    Write-Host "`nSetup stopped: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'Fix the problem above and run setup again; it picks up where it left off.'
    exit 1
}
