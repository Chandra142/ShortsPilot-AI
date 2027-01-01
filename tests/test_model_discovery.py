"""Tests for Gemini model discovery, deprecation filtering, ranking, and SQLite catalog."""

from __future__ import annotations

from core.model_discovery import ModelDiscoveryService, classify_gemini_model_object


def test_model_discovery_filters_deprecated_and_paid_models(tmp_db):
    raw_models = [
        {"name": "models/gemini-2.5-flash", "display_name": "Old 2.5"},
        {"name": "models/gemini-1.5-pro", "display_name": "Old 1.5"},
        {"name": "models/gemini-embedding-001", "display_name": "Embedding"},
        {"name": "models/gemini-nano-banana-3", "display_name": "Image Paid"},
        {"name": "models/lyria-4", "display_name": "Music Paid"},
        {"name": "models/gemini-4-hydrogen", "display_name": "Gemini 4 Hydrogen"},
        {"name": "models/gemini-helium", "display_name": "Gemini Helium"},
        {"name": "models/gemini-3.5-flash-lite", "display_name": "Flash Lite"},
    ]
    parsed = [classify_gemini_model_object(m) for m in raw_models]
    svc = ModelDiscoveryService(tmp_db)
    svc.save_catalog("gemini", parsed)

    usable = svc.load_catalog("gemini", only_usable=True)
    usable_ids = [m.model_id for m in usable]

    assert "gemini-helium" in usable_ids
    assert "gemini-4-hydrogen" in usable_ids
    assert "gemini-3.5-flash-lite" in usable_ids
    assert "gemini-2.5-flash" not in usable_ids
    assert "gemini-1.5-pro" not in usable_ids
    assert "gemini-embedding-001" not in usable_ids
    assert "gemini-nano-banana-3" not in usable_ids
    assert "lyria-4" not in usable_ids

    best = svc.select_best_model("gemini", "auto", allow_paid=False)
    assert best == "gemini-helium"
