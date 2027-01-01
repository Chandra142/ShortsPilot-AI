# ShortsPilot AI - Backup SQLite Database (excludes .env and secrets/)
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
& (Join-Path $ProjectRoot ".venv\Scripts\python.exe") (Join-Path $ProjectRoot "main.py") backup
