"""Tests for SQLite database, migrations, backup, job transitions, and stale recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.job_manager import JobManager


def test_job_lifecycle_and_atomic_claiming(tmp_db):
    jm = JobManager(tmp_db)
    j1 = jm.create_job(mode="manual", topic_text="Topic 1", idempotency_key="idem:1")
    j1_dup = jm.create_job(mode="manual", topic_text="Topic 1", idempotency_key="idem:1")
    assert j1["id"] == j1_dup["id"]

    j2 = jm.create_job(mode="manual", topic_text="Topic 2")
    claimed1 = jm.claim_next_job("workerA")
    assert claimed1 is not None and claimed1["id"] == j1["id"]
    # Second worker must NOT claim j2 while j1 is active (MAX_CONCURRENT_JOBS=1)!
    assert jm.claim_next_job("workerB") is None

    # Invalid transition rejected
    with pytest.raises(ValueError):
        jm.transition(j1["id"], "PUBLISHED")

    jm.transition(j1["id"], "PLANNING_SCENES", progress_pct=30)
    jm.transition(j1["id"], "GENERATING_VOICE", progress_pct=45)
    jm.transition(j1["id"], "COLLECTING_VISUALS", progress_pct=60)
    jm.transition(j1["id"], "RENDERING", progress_pct=75)
    jm.transition(j1["id"], "CHECKING_QUALITY", progress_pct=90)
    jm.transition(j1["id"], "READY_FOR_REVIEW", progress_pct=100)

    # Now workerB can claim j2
    claimed2 = jm.claim_next_job("workerB")
    assert claimed2 is not None and claimed2["id"] == j2["id"]


def test_stale_job_recovery_and_backup(tmp_db, tmp_path):
    jm = JobManager(tmp_db)
    j = jm.create_job(mode="manual", topic_text="Stale")
    jm.claim_specific_job(j["id"])
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds")
    tmp_db.execute("UPDATE generation_jobs SET heartbeat_at = ? WHERE id = ?", (old_ts, j["id"]))
    recovered = jm.recover_stale_jobs(stale_minutes=30)
    assert j["id"] in recovered
    assert jm.get_job(j["id"])["status"] == "FAILED"

    backup_file = tmp_db.backup_to(tmp_path / "bk.db")
    assert backup_file.exists() and backup_file.stat().st_size > 4096


def test_paused_job_recovery_transition(tmp_db):
    jm = JobManager(tmp_db)
    j = jm.create_job(mode="autonomous", topic_text="Cloud Pause")
    jm.claim_specific_job(j["id"])
    jm.transition(j["id"], "PAUSED_WAITING_API", error_message="Needs Gemini confirmation")
    assert jm.get_job(j["id"])["status"] == "PAUSED_WAITING_API"
    assert jm.retry_job(j["id"]) is True
    assert jm.get_job(j["id"])["status"] == "QUEUED"
    assert jm.claim_specific_job(j["id"]) is True
    assert jm.get_job(j["id"])["status"] == "GENERATING_SCRIPT"
