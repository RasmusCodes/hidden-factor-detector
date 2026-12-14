# Data refresh for the Hidden Factor Detector, as run by the weekly Windows task "hfd data refresh"
# (see scripts/register_refresh_task.ps1). Downloads the public sources, rebuilds data/processed and
# re-exports the web bundle (scripts/refresh_data.py); appends everything to logs/refresh.log.
# Nothing is committed, pushed or published.
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$log = Join-Path $logs "refresh.log"
$py = Join-Path $root ".venv\Scripts\python.exe"
$script = Join-Path $root "scripts\refresh_data.py"
Set-Location $root
# cmd does the redirection: PowerShell 5.1 would write the log as UTF-16; -u flushes progress lines
cmd.exe /c "`"$py`" -u `"$script`" >> `"$log`" 2>&1"
$code = $LASTEXITCODE
cmd.exe /c "echo %date% %time% refresh exit code $code >> `"$log`""
exit $code
