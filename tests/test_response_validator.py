"""Tests for strict Pydantic schema & Hindi content validation."""

from __future__ import annotations

import json

from core.response_validator import extract_json_object, validate_content_package


def test_valid_content_package_passes(sample_package):
    parsed, errors = validate_content_package(sample_package)
    assert parsed is not None
    assert errors == []
    assert len(parsed.scenes) == 5


def test_markdown_fenced_json_extracted(sample_package):
    fenced = "```json\n" + json.dumps(sample_package, ensure_ascii=False) + "\n```"
    obj, err = extract_json_object(fenced)
    assert err == ""
    assert obj is not None
    assert obj["topic"] == sample_package["topic"]


def test_non_hindi_or_short_script_rejected(sample_package):
    bad = dict(sample_package)
    bad["script_hindi"] = "This is purely an English motivational quote repeated several times without Devanagari."
    parsed, errors = validate_content_package(bad)
    assert parsed is None
    assert any("Devanagari" in e for e in errors)


def test_duplicate_scene_narration_rejected(sample_package):
    sample_package["scenes"][1]["narration_hindi"] = sample_package["scenes"][0]["narration_hindi"]
    parsed, errors = validate_content_package(sample_package)
    assert parsed is None
    assert any("Duplicate" in e for e in errors)
