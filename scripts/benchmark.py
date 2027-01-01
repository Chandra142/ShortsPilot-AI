"""Real resource usage benchmark using psutil during a Shorts generation cycle."""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import load_settings
from core.pipeline import ShortsPipeline
from core.resource_monitor import directory_size_mb, get_resource_snapshot
from core.script_generator import SAMPLE_OFFLINE_SCRIPT
from database.db import Database


def run_benchmark(offline_demo: bool = True, preview: bool = False) -> dict:
    settings = load_settings()
    db = Database(settings.database_path)
    before = get_resource_snapshot(settings.output_dir)
    pipeline = ShortsPipeline(settings, db)
    t0 = time.perf_counter()
    res = pipeline.run(
        mode="manual" if offline_demo else "semi_auto",
        topic="हर दिन दस मिनट की पढ़ाई",
        category="student_motivation",
        manual_script=SAMPLE_OFFLINE_SCRIPT if offline_demo else None,
        tts_provider="espeak" if offline_demo else None,
        visual_source="procedural" if offline_demo else None,
        allow_procedural_fallback=True if offline_demo else None,
        enforce_resource_limits=False if offline_demo else True,
        preview_mode=preview,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    after = get_resource_snapshot(settings.output_dir)
    size_mb = round(res.final_video_path.stat().st_size / (1024 * 1024), 3)
    report = {
        "os": f"{platform.system()} {platform.release()}",
        "python": platform.python_version(),
        "video_id": res.video_id,
        "output_path": str(res.final_video_path),
        "output_size_mb": size_mb,
        "duration_seconds": res.generation_report["actual_duration_seconds"],
        "processing_seconds": elapsed,
        "quality_status": res.quality_report.overall_status,
        "before_available_ram_mb": before.available_ram_mb,
        "after_available_ram_mb": after.available_ram_mb,
        "total_ram_mb": before.total_ram_mb,
        "peak_stats": res.generation_report["resource_usage"],
        "temp_dir_mb_after": round(directory_size_mb(settings.temp_dir), 3),
        "measurement_note": "Sampled via psutil at 0.5s intervals (Python RSS + unique recursive children).",
    }
    db.close_thread_conn()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--cloud", action="store_true")
    p.add_argument("--preview", action="store_true")
    args = p.parse_args()
    run_benchmark(offline_demo=not args.cloud, preview=args.preview)
