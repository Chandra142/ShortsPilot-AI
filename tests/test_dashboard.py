"""Headless Streamlit AppTest smoke test covering minimal 4+1 studio pages."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


def test_app_entrypoint_and_pages_render_without_exception():
    at = AppTest.from_file(APP_PATH, default_timeout=25)
    at.run()
    assert not at.exception, f"Home raised: {at.exception}"
    # Minimal Home shows 4 calm KPI metrics (Today's videos, Published, Channel views, Learning phase).
    assert len(at.metric) == 4

    for page_rel in [
        "dashboard/create.py",
        "dashboard/library.py",
        "dashboard/schedule.py",
        "dashboard/studio_settings.py",
    ]:
        at.switch_page(page_rel).run()
        assert not at.exception, f"{page_rel} raised: {at.exception}"
