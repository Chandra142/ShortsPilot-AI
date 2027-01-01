"""Optional official Pexels API client for vertical HD stock footage and photos.

Streams downloads directly to disk with bounded file size, timeouts, creator credits,
SHA-256 deduplication, and recent-usage avoidance so Shorts never look repetitive.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import requests

from core.security import redact_secrets, register_secrets, sha256_file
from database.db import Database, new_id, utc_now_iso

PEXELS_VIDEO_SEARCH_URL = "https://api.pexels.com/videos/search"


class PexelsProvider:
    """Official Pexels REST client with vertical HD preference, streaming disk cache, and dedupe."""

    name = "pexels"

    def __init__(
        self,
        api_key: str,
        cache_dir: Path,
        db: Optional[Database] = None,
        timeout_seconds: int = 25,
        session: Optional[requests.Session] = None,
    ):
        self.api_key = (api_key or "").strip()
        if self.api_key:
            register_secrets([self.api_key])
        self.cache_dir = Path(cache_dir) / "pexels"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.db = db
        self.timeout_seconds = timeout_seconds
        self._session = session

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": self.api_key}

    def test_connection(self) -> Dict[str, Any]:
        if not self.is_configured():
            return {"ok": False, "message": "PEXELS_API_KEY is not configured."}
        client = self._session or requests
        try:
            resp = client.get(
                PEXELS_VIDEO_SEARCH_URL,
                headers=self._headers(),
                params={"query": "study", "orientation": "portrait", "per_page": 1},
                timeout=min(15, self.timeout_seconds),
            )
            if resp.status_code == 200:
                return {"ok": True, "message": "Connected to Pexels API.", "total_results": (resp.json() or {}).get("total_results", 0)}
            return {"ok": False, "message": f"Pexels HTTP {resp.status_code}: {redact_secrets(resp.text[:160])}"}
        except Exception as exc:
            return {"ok": False, "message": f"Pexels connection error: {redact_secrets(str(exc))}"}

    def search_videos(self, query: str, per_page: int = 10) -> List[Dict[str, Any]]:
        if not self.is_configured():
            return []
        client = self._session or requests
        try:
            resp = client.get(
                PEXELS_VIDEO_SEARCH_URL,
                headers=self._headers(),
                params={"query": query, "orientation": "portrait", "size": "medium", "per_page": per_page},
                timeout=self.timeout_seconds,
            )
            if resp.status_code != 200:
                return []
            data = resp.json() or {}
        except Exception:
            return []
        return list(data.get("videos", []))

    def _recently_used_source_urls(self, limit: int = 40) -> Set[str]:
        if self.db is None:
            return set()
        rows = self.db.fetch_all(
            """
            SELECT a.source_url FROM asset_usage u
            JOIN assets a ON a.id = u.asset_id
            WHERE a.source_provider = 'pexels' AND a.source_url != ''
            ORDER BY u.used_at DESC LIMIT ?
            """,
            (limit,),
        )
        return {r["source_url"] for r in rows if r.get("source_url")}

    def search_and_download_vertical_clip(
        self,
        query: str,
        target_width: int = 720,
        exclude_paths: Optional[Set[str]] = None,
        prefer_unused: bool = True,
    ) -> Optional[Dict[str, Any]]:
        excluded = exclude_paths or set()
        recent_urls = self._recently_used_source_urls() if prefer_unused else set()
        videos = self.search_videos(query, per_page=10)
        if not videos:
            return None

        # Sort unseen videos ahead of recently used ones to avoid repetitive Shorts!
        videos.sort(key=lambda v: (1 if str(v.get("url") or "") in recent_urls else 0))

        for vid in videos:
            files = vid.get("video_files") or []
            mp4_files = [
                f for f in files
                if str(f.get("file_type", "")).lower() == "video/mp4"
                and (f.get("height") or 0) >= (f.get("width") or 0)
                and (f.get("width") or 0) >= 480
            ]
            if not mp4_files:
                continue
            # Prefer vertical HD >= target_width without downloading giant 4K files on an 8 GB RAM laptop.
            def _rank_file(f: dict) -> tuple[int, int]:
                w = int(f.get("width") or 0)
                too_small = 1 if w < target_width else 0
                return (too_small, abs(w - target_width))

            mp4_files.sort(key=_rank_file)
            chosen = mp4_files[0]
            dl_url = chosen.get("link")
            if not dl_url:
                continue
            local_file = self.cache_dir / f"pexels_{vid.get('id')}.mp4"
            if str(local_file) in excluded:
                continue
            if not local_file.exists():
                if not self._stream_download(dl_url, local_file):
                    continue
            file_hash = sha256_file(local_file)
            user = vid.get("user") or {}
            record = {
                "id": new_id("ast"),
                "asset_type": "video",
                "source_provider": "pexels",
                "local_path": str(local_file),
                "file_hash": file_hash,
                "title": f"Pexels video {vid.get('id')}",
                "keywords": [query],
                "creator_name": str(user.get("name") or ""),
                "creator_url": str(user.get("url") or ""),
                "source_url": str(vid.get("url") or ""),
                "license_name": "Pexels License",
                "license_verified": True,
                "width": chosen.get("width"),
                "height": chosen.get("height"),
                "duration_seconds": vid.get("duration"),
            }
            if self.db is not None:
                self._save_asset(record)
            return record
        return None

    def _stream_download(self, url: str, target: Path, max_bytes: int = 45 * 1024 * 1024) -> bool:
        """Stream directly to disk in 64 KB chunks (minimal RAM footprint)."""
        client = self._session or requests
        tmp = target.with_suffix(".part")
        try:
            with client.get(url, stream=True, timeout=self.timeout_seconds) as resp:
                if resp.status_code != 200:
                    return False
                written = 0
                with tmp.open("wb") as handle:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > max_bytes:
                            tmp.unlink(missing_ok=True)
                            return False
                        handle.write(chunk)
            tmp.replace(target)
            return True
        except Exception:
            tmp.unlink(missing_ok=True)
            return False

    def _save_asset(self, rec: Dict[str, Any]) -> None:
        existing = self.db.fetch_one("SELECT id FROM assets WHERE file_hash = ?", (rec["file_hash"],))
        if existing:
            rec["id"] = existing["id"]
            return
        now_iso = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO assets (
                id, asset_type, source_provider, local_path, file_hash, title,
                keywords_json, creator_name, creator_url, source_url,
                license_name, license_verified, width, height, duration_seconds,
                downloaded_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec["id"], rec["asset_type"], rec["source_provider"], rec["local_path"],
                rec["file_hash"], rec["title"], json.dumps(rec["keywords"]),
                rec["creator_name"], rec["creator_url"], rec["source_url"],
                rec["license_name"], 1 if rec["license_verified"] else 0,
                rec.get("width"), rec.get("height"), rec.get("duration_seconds"),
                now_iso, now_iso,
            ),
        )
