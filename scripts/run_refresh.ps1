# Data refresh for the Hidden Factor Detector, as run by the weekly Windows task "hfd data refresh"
# (see scripts/register_refresh_task.ps1). Downloads the public sources, rebuilds data/processed and
# re-exports the web bundle (scripts/refresh_data.py). Then, only if the refresh exited 0, publishes the
# new bundle to GitHub and the site when every check passes (scripts/publish_web.py,
# docs/web_publish_rule.md). Appends everything to logs/refresh.log. A refresh run by hand publishes nothing.
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "logs"
New-Item -ItemType Directory -Force $logs | Out-Null
$log = Join-Path $logs "refresh.log"
$py = Join-Path $root ".venv\Scripts\python.exe"
$script = Join-Path $root "scripts\refresh_data.py"
$publish = Join-Path $root "scripts\publish_web.py"
Set-Location $root
# cmd does the redirection: PowerShell 5.1 would write the log as UTF-16; -u flushes progress lines
cmd.exe /c "`"$py`" -u `"$script`" >> `"$log`" 2>&1"
$code = $LASTEXITCODE
cmd.exe /c "echo %date% %time% refresh exit code $code >> `"$log`""
if ($code -eq 0) {
    cmd.exe /c "`"$py`" -u `"$publish`" >> `"$log`" 2>&1"
    $code = $LASTEXITCODE
    cmd.exe /c "echo %date% %time% publish exit code $code >> `"$log`""
}
exit $code
