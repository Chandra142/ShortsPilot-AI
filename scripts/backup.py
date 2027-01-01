"""Safe SQLite database & manifest backup script (excludes secrets and .env!)."""

from __future__ import annotations

import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import load_settings
from database.db import Database


def create_backup() -> Path:
    settings = load_settings()
    settings.ensure_directories()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = settings.database_path.parent / "backups" / f"backup_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)

    db = Database(settings.database_path)
    db_dest = backup_dir / settings.database_path.name
    db.backup_to(db_dest)
    db.close_thread_conn()

    # Copy non-secret manifests only (NEVER .env or secrets/)
    manifests = settings.assets_dir / "manifests"
    if manifests.exists():
        shutil.copytree(manifests, backup_dir / "manifests", dirs_exist_ok=True)

    print(f"Backup created successfully: {backup_dir}")
    print("Note: .env and secrets/ were intentionally excluded for security.")
    return backup_dir


if __name__ == "__main__":
    create_backup()
