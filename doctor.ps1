# ShortsPilot AI - Environment Diagnostics Wrapper
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { Write-Error "Run .\setup.ps1 first."; exit 1 }
& $Python (Join-Path $ProjectRoot "main.py") doctor
exit $LASTEXITCODE
