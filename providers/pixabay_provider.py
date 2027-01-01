"""Disabled optional Pixabay provider placeholder kept for future opt-in use.

Pixabay is disabled by default (`PIXABAY_ENABLED=false`) due to strict rate limits.
"""

from __future__ import annotations

from typing import Dict


class PixabayProvider:
    name = "pixabay"

    def __init__(self, api_key: str = "", enabled: bool = False):
        self.api_key = (api_key or "").strip()
        self.enabled = enabled

    def is_configured(self) -> bool:
        return bool(self.enabled and self.api_key)

    def test_connection(self) -> Dict[str, object]:
        if not self.enabled:
            return {"ok": False, "message": "Pixabay provider is disabled (PIXABAY_ENABLED=false)."}
        if not self.api_key:
            return {"ok": False, "message": "PIXABAY_API_KEY is not configured."}
        return {"ok": False, "message": "Pixabay live calls are disabled by default; use Wikimedia Commons."}
