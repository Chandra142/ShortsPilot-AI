# Local Deployment & Portability Guide

## Launching ShortsPilot AI Locally

```powershell
.\run.ps1
```

- Uses `.venv\Scripts\python.exe` directly (works even when PowerShell blocks activation scripts).
- Binds Streamlit strictly to `http://127.0.0.1:8501` (localhost only).
- Writes tracked PID to `logs/streamlit.pid`.

## Stopping Safely

```powershell
.\stop.ps1
```

Stops only the application-owned PID recorded in `logs/streamlit.pid`. Never kills unrelated Python or FFmpeg processes.

## Daily Automation (Active: 2 Shorts/Day + Nightly Analytics, `Asia/Kolkata`)

Legacy single task `ShortsPilotAI_DailyGenerator` has been cleanly replaced by 3 non-overlapping Windows Task Scheduler tasks (`StartWhenAvailable=True`, `MultipleInstances=IgnoreNew`, exact `.venv\Scripts\python.exe`):

| Task Name | Time (IST) | Command | Purpose |
|---|---|---|---|
| `ShortsPilotAI_Generate_Slot1` | `08:00` | `main.py daily --slot 1` | Generate Short 1 (different category during exploration) |
| `ShortsPilotAI_Generate_Slot2` | `14:00` | `main.py daily --slot 2` | Generate Short 2 (different category during exploration) |
| `ShortsPilotAI_Analytics_Sync` | `22:00` | `main.py analyze` | Sync real YouTube stats & update audience strategy |

- **Publishing Slot Defaults:** `12:30 PM IST` & `07:00 PM IST` (`REVIEW_REQUIRED_BEFORE_PUBLICATION=true`, unattended public OFF)
- **Pause/Resume:** Toggle **Daily automation** on the **Schedule** page (`Enable-ScheduledTask` / `Disable-ScheduledTask` across all 3 tasks).

Commands:

```powershell
.\install_scheduler.ps1 -Slot1Time "08:00" -Slot2Time "14:00" -AnalyticsTime "22:00"
.\remove_scheduler.ps1
.\.venv\Scripts\python.exe main.py daily --slot 1
.\.venv\Scripts\python.exe main.py analyze
```

> **Important:** Your laptop must be powered on/available for local generation to run. Sleep/wake behavior depends on Windows settings. Local generation and YouTube server-side publication scheduling are separate operations.

## Backup & Moving to Another Windows PC

Run `.\backup.ps1` to back up `data/shortspilot.db` (secrets and `.env` are excluded intentionally).
To migrate: copy source files, `data/backups/`, and `output/`; keep `.env` and `secrets/` transferred securely via offline storage; run `.\setup.ps1` on the new PC.
