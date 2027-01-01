"""Download verified open-licensed Noto Sans Devanagari fonts (OFL 1.1)."""

from __future__ import annotations

import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import load_settings

FONT_URLS = {
    "NotoSansDevanagari-Regular.ttf": "https://github.com/notofonts/noto-fonts/raw/main/hinted/ttf/NotoSansDevanagari/NotoSansDevanagari-Regular.ttf",
    "NotoSansDevanagari-Bold.ttf": "https://github.com/notofonts/noto-fonts/raw/main/hinted/ttf/NotoSansDevanagari/NotoSansDevanagari-Bold.ttf",
    "NotoSansDevanagari-OFL.txt": "https://github.com/notofonts/devanagari/raw/main/OFL.txt",
}


def download_fonts() -> int:
    settings = load_settings()
    fonts_dir = settings.assets_dir / "fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    ok = True
    for name, url in FONT_URLS.items():
        target = fonts_dir / name
        if target.exists() and target.stat().st_size > 1000:
            print(f"[SKIP] {name} already exists ({target.stat().st_size} bytes)")
            continue
        try:
            resp = requests.get(url, timeout=45)
            resp.raise_for_status()
            target.write_bytes(resp.content)
            print(f"[OK]   {name} ({len(resp.content)} bytes)")
        except Exception as exc:
            print(f"[WARN] Could not download {name}: {exc}")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(download_fonts())
