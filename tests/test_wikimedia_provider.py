"""Comprehensive tests for WikimediaCommonsProvider (mocked HTTP, zero network spend)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from core.footage_manager import FootageManager, VisualAssetsUnavailableError
from core.metadata_generator import build_metadata
from core.scene_planner import SceneSpec
from providers.pixabay_provider import PixabayProvider
from providers.wikimedia_provider import (
    USER_AGENT,
    WikimediaCommonsProvider,
    classify_wikimedia_license,
)


@pytest.mark.parametrize(
    "short,usage,expected_ok,expected_attr",
    [
        ("Public domain", "Public domain", True, False),
        ("PD-self", "", True, False),
        ("CC0", "Creative Commons Zero", True, False),
        ("CC BY 4.0", "Creative Commons Attribution 4.0", True, True),
        ("CC BY 3.0", "", True, True),
        ("CC BY-SA 4.0", "ShareAlike", False, True),
        ("CC BY-NC 4.0", "Non-Commercial", False, True),
        ("CC BY-ND 4.0", "No Derivatives", False, True),
        ("Fair use", "", False, True),
        ("", "", False, True),
        ("Copyrighted", "All rights reserved", False, True),
    ],
)
def test_wikimedia_license_verification(short, usage, expected_ok, expected_attr):
    ok, label, _, attr = classify_wikimedia_license(
        {"LicenseShortName": {"value": short}, "UsageTerms": {"value": usage}, "AttributionRequired": {"value": "true"}}
    )
    assert ok is expected_ok
    if expected_ok:
        assert attr is expected_attr
        assert label


def test_wikimedia_search_filters_irrelevant_and_prefers_vertical(tmp_path):
    fake_session = MagicMock()
    fake_session.headers = {}
    search_resp = MagicMock(status_code=200)
    search_resp.json.return_value = {
        "query": {
            "pages": {
                "1": {
                    "pageid": 1,
                    "title": "File:Company_logo_sunrise.png",
                    "imageinfo": [{"mime": "image/png", "width": 1000, "height": 1000, "url": "https://upload.wikimedia.org/logo.png", "extmetadata": {"LicenseShortName": {"value": "CC0"}}}],
                },
                "2": {
                    "pageid": 2,
                    "title": "File:Sunrise_mountains_landscape.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1600, "height": 900, "thumburl": "https://upload.wikimedia.org/land.jpg", "thumbwidth": 1080, "thumbheight": 608, "url": "https://upload.wikimedia.org/land_full.jpg", "descriptionurl": "https://commons.wikimedia.org/wiki/File:Sunrise_mountains_landscape.jpg", "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}, "Artist": {"value": "<a href='x'>Alice</a>"}}}],
                },
                "3": {
                    "pageid": 3,
                    "title": "File:Sunrise_vertical_morning.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1920, "thumburl": "https://upload.wikimedia.org/vert.jpg", "thumbwidth": 1080, "thumbheight": 1920, "url": "https://upload.wikimedia.org/vert_full.jpg", "descriptionurl": "https://commons.wikimedia.org/wiki/File:Sunrise_vertical_morning.jpg", "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "Bob"}}}],
                },
                "4": {
                    "pageid": 4,
                    "title": "File:Sunrise_noncommercial.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1920, "url": "https://upload.wikimedia.org/nc.jpg", "extmetadata": {"LicenseShortName": {"value": "CC BY-NC 4.0"}}}],
                },
            }
        }
    }
    fake_session.get.return_value = search_resp
    wm = WikimediaCommonsProvider(tmp_path, session=fake_session, sleep_fn=lambda _: None)
    assert fake_session.headers["User-Agent"] == USER_AGENT

    hits = wm.search_media("sunrise", media_type="bitmap")
    titles = [h["title"] for h in hits]
    assert "Company_logo_sunrise.png" not in titles
    assert "Sunrise_noncommercial.jpg" not in titles
    assert titles[0] == "Sunrise_vertical_morning.jpg"  # Vertical + CC0 ranks first!
    alice_hit = next(h for h in hits if h["page_id"] == 2)
    assert alice_hit["creator_name"] == "Alice"  # HTML stripped cleanly!


def test_wikimedia_handles_429_retry_after_and_streams_download(tmp_path, tmp_db):
    sleeps = []
    fake_session = MagicMock()
    fake_session.headers = {}

    rate_resp = MagicMock(status_code=429, headers={"Retry-After": "3"})
    ok_search = MagicMock(status_code=200)
    ok_search.json.return_value = {
        "query": {
            "pages": {
                "77": {
                    "pageid": 77,
                    "title": "File:Open_book_sunrise.jpg",
                    "imageinfo": [{
                        "mime": "image/jpeg",
                        "width": 1080,
                        "height": 1600,
                        "thumburl": "https://upload.wikimedia.org/77.jpg",
                        "thumbwidth": 1080,
                        "thumbheight": 1600,
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Open_book_sunrise.jpg",
                        "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}, "Artist": {"value": "Jane Doe"}},
                    }],
                }
            }
        }
    }
    dl_resp = MagicMock(status_code=200, headers={})
    dl_resp.__enter__.return_value = dl_resp
    dl_resp.iter_content.return_value = [b"\xff\xd8\xff\xe0" + b"A" * 2048]
    fake_session.get.side_effect = [rate_resp, ok_search, dl_resp]

    wm = WikimediaCommonsProvider(tmp_path, db=tmp_db, session=fake_session, sleep_fn=sleeps.append)
    asset = wm.search_and_download_asset(["open book"], prefer_video=False, use_fallback_queries=False)
    assert asset is not None
    assert asset["source_provider"] == "wikimedia"
    assert asset["license_name"] == "CC BY 4.0"
    assert asset["attribution_required"] is True
    assert 3.0 in sleeps

    # Verify attribution (including modifications!) flows into YouTube description credits!
    meta = build_metadata(topic="Test", category="student_motivation", script_hindi="पढ़ाई जरूरी है।", sources=[asset])
    assert "Jane Doe" in meta["description"]
    assert "CC BY 4.0" in meta["description"]
    assert "Changes:" in meta["description"]


def test_footage_manager_disabled_wikimedia_and_pixabay_stub(tmp_settings, tmp_db, tmp_path):
    tmp_settings.wikimedia_enabled = False
    tmp_settings.allow_procedural_fallback = False
    fm = FootageManager(tmp_settings, db=tmp_db)
    scenes = [SceneSpec("s1", 1, "पढ़ाई", ["books"], "d", "sunrise_horizon", "hopeful", ["पढ़ाई"])]
    with pytest.raises(VisualAssetsUnavailableError):
        fm.collect_for_scenes(scenes, tmp_path, source_mode="wikimedia", enforce_resource_limits=False)

    px = PixabayProvider("dummy", enabled=False)
    assert px.is_configured() is False
    assert px.test_connection()["ok"] is False


def test_wikimedia_rejects_military_antique_and_irrelevant_hits(tmp_path):
    fake_session = MagicMock()
    fake_session.headers = {}
    search_resp = MagicMock(status_code=200)
    search_resp.json.return_value = {
        "query": {
            "pages": {
                "10": {
                    "pageid": 10,
                    "title": "File:School_opening_DVIDS205537.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "url": "https://upload.wikimedia.org/dvids.jpg", "extmetadata": {"LicenseShortName": {"value": "Public domain"}}}],
                },
                "11": {
                    "pageid": 11,
                    "title": "File:Wheelchair_with_writing_desk.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "url": "https://upload.wikimedia.org/wheel.jpg", "extmetadata": {"LicenseShortName": {"value": "Public domain"}}}],
                },
                "12": {
                    "pageid": 12,
                    "title": "File:Herball_Wellcome_L0060528.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "url": "https://upload.wikimedia.org/well.jpg", "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}}}],
                },
                "13": {
                    "pageid": 13,
                    "title": "File:Random_apple_pie.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "url": "https://upload.wikimedia.org/pie.jpg", "extmetadata": {"LicenseShortName": {"value": "Public domain"}}}],
                },
                "14": {
                    "pageid": 14,
                    "title": "File:Open_notebook_on_desk.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "thumburl": "https://upload.wikimedia.org/nb.jpg", "thumbwidth": 1080, "thumbheight": 1600, "descriptionurl": "https://commons.wikimedia.org/wiki/File:Open_notebook_on_desk.jpg", "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "Modern Photog"}}}],
                },
            }
        }
    }
    fake_session.get.return_value = search_resp
    wm = WikimediaCommonsProvider(tmp_path, session=fake_session, sleep_fn=lambda _: None)
    hits = wm.search_media("notebook desk", media_type="bitmap")
    assert [h["title"] for h in hits] == ["Open_notebook_on_desk.jpg"]


def test_wikimedia_blocks_firefighter_flower_military_and_desc_only_matches(tmp_path):
    fake_session = MagicMock()
    fake_session.headers = {}
    search_resp = MagicMock(status_code=200)
    search_resp.json.return_value = {
        "query": {
            "pages": {
                "21": {
                    "pageid": 21,
                    "title": "File:Lilac Flowers of Doom!.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "url": "https://upload.wikimedia.org/lilac.jpg", "extmetadata": {"LicenseShortName": {"value": "CC BY 2.0"}, "ImageDescription": {"value": "exam fear stress"}}}],
                },
                "22": {
                    "pageid": 22,
                    "title": "File:Fire department teaches children not to fear firefighters.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "url": "https://upload.wikimedia.org/fire.jpg", "extmetadata": {"LicenseShortName": {"value": "Public domain"}}}],
                },
                "23": {
                    "pageid": 23,
                    "title": "File:Gear Up for Success at LA AFB.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "url": "https://upload.wikimedia.org/afb.jpg", "extmetadata": {"LicenseShortName": {"value": "Public domain"}}}],
                },
                "24": {
                    "pageid": 24,
                    "title": "File:Misty_mountain_sunrise_dawn.jpg",
                    "imageinfo": [{"mime": "image/jpeg", "width": 1080, "height": 1600, "thumburl": "https://upload.wikimedia.org/mtn.jpg", "thumbwidth": 1080, "thumbheight": 1600, "descriptionurl": "https://commons.wikimedia.org/wiki/File:Misty_mountain_sunrise_dawn.jpg", "extmetadata": {"LicenseShortName": {"value": "CC0"}, "Artist": {"value": "Nature Photog"}}}],
                },
            }
        }
    }
    fake_session.get.return_value = search_resp
    wm = WikimediaCommonsProvider(tmp_path, session=fake_session, sleep_fn=lambda _: None)
    hits = wm.search_media("misty mountain sunrise", media_type="bitmap")
    assert [h["title"] for h in hits] == ["Misty_mountain_sunrise_dawn.jpg"]
