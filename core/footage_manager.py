"""Cloud-first visual asset manager: Wikimedia Commons keyless primary.

Priority:
- Primary: Wikimedia Commons official MediaWiki Action API (no API key required).
- Optional disabled-by-default: Pexels (`PEXELS_ENABLED=false`), Pixabay (`PIXABAY_ENABLED=false`).
- Optional local footage (`assets/footage` with verified license).
- Procedural backgrounds ONLY when explicitly requested or `ALLOW_PROCEDURAL_FALLBACK=true`.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import Settings
from core.background_generator import generate_background_image
from core.resource_monitor import check_critical_thresholds
from core.scene_planner import SceneSpec
from core.security import sha256_file
from database.db import Database, new_id, utc_now_iso
from providers.pexels_provider import PexelsProvider
from providers.pixabay_provider import PixabayProvider
from providers.wikimedia_provider import WikimediaCommonsProvider

SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg"}
SUPPORTED_VIDEO_EXTS = {".mp4", ".webm", ".ogv"}


class VisualAssetsUnavailableError(RuntimeError):
    """Raised when configured visual providers cannot supply verified-license media."""


class ResourceGuardError(RuntimeError):
    """Raised mid-pipeline when RAM or disk crosses critical thresholds."""


def probe_media_metadata(path: Path, ffprobe_path: str = "ffprobe") -> Optional[Dict[str, Any]]:
    cmd = [ffprobe_path, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            return None
        return json.loads(proc.stdout)
    except Exception:
        return None


class FootageManager:
    """Collects verified-license vertical visuals with Wikimedia Commons as keyless primary."""

    def __init__(self, settings: Settings, db: Optional[Database] = None):
        self.settings = settings
        self.db = db
        self.wikimedia = WikimediaCommonsProvider(
            cache_dir=settings.cache_dir,
            db=db,
            max_requests_per_minute=settings.wikimedia_max_requests_per_minute,
        )
        self.pexels = PexelsProvider(
            api_key=settings.pexels_api_key if settings.pexels_enabled else "",
            cache_dir=settings.cache_dir,
            db=db,
        )
        self.pixabay = PixabayProvider(
            api_key=settings.pixabay_api_key,
            enabled=settings.pixabay_enabled,
        )

    def scan_local_footage(self) -> List[Dict[str, Any]]:
        footage_dir = self.settings.assets_dir / "footage"
        footage_dir.mkdir(parents=True, exist_ok=True)
        found: List[Dict[str, Any]] = []
        for path in sorted(footage_dir.iterdir()):
            if not path.is_file():
                continue
            ext = path.suffix.lower()
            if ext not in SUPPORTED_IMAGE_EXTS and ext not in SUPPORTED_VIDEO_EXTS:
                continue
            info = probe_media_metadata(path, self.settings.ffprobe_path)
            if not info:
                continue
            v_stream = next((s for s in (info.get("streams") or []) if s.get("codec_type") == "video"), None)
            if not v_stream:
                continue
            dur = float((info.get("format") or {}).get("duration") or 0.0)
            asset_type = "video" if ext in SUPPORTED_VIDEO_EXTS else "image"
            file_hash = sha256_file(path)
            existing = self.db.fetch_one("SELECT * FROM assets WHERE file_hash = ?", (file_hash,)) if self.db else None
            if existing:
                found.append(existing)
                continue
            rec = {
                "id": new_id("ast"),
                "asset_type": asset_type,
                "source_provider": "local",
                "local_path": str(path),
                "file_hash": file_hash,
                "title": path.stem,
                "keywords": [w.lower() for w in path.stem.replace("-", "_").split("_") if w],
                "creator_name": "",
                "creator_url": "",
                "source_url": "",
                "license_name": "unknown",
                "license_verified": False,
                "width": int(v_stream.get("width") or 0),
                "height": int(v_stream.get("height") or 0),
                "duration_seconds": dur if asset_type == "video" else None,
            }
            if self.db is not None:
                self._persist_asset(rec)
            found.append(rec)
        return found

    def _persist_asset(self, rec: Dict[str, Any]) -> str:
        if self.db is None:
            return rec["id"]
        existing = self.db.fetch_one("SELECT id FROM assets WHERE file_hash = ?", (rec.get("file_hash"),))
        if existing:
            return existing["id"]
        now_iso = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO assets (
                id, asset_type, source_provider, local_path, file_hash, title,
                keywords_json, creator_name, creator_url, source_url,
                license_name, license_verified, width, height, duration_seconds, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec["id"], rec["asset_type"], rec["source_provider"], rec["local_path"],
                rec.get("file_hash"), rec.get("title", ""), json.dumps(rec.get("keywords", []), ensure_ascii=False),
                rec.get("creator_name", ""), rec.get("creator_url", ""), rec.get("source_url", ""),
                rec.get("license_name", "unknown"), 1 if rec.get("license_verified") else 0,
                rec.get("width"), rec.get("height"), rec.get("duration_seconds"), now_iso,
            ),
        )
        return rec["id"]

    def _match_local(self, keywords: List[str], used_paths: set[str]) -> Optional[Dict[str, Any]]:
        if self.db is None:
            return None
        rows = self.db.fetch_all("SELECT * FROM assets WHERE source_provider = 'local' AND license_verified = 1")
        kw_lower = {k.lower() for kw in keywords for k in kw.split() if len(k) >= 3}
        best = None
        best_score = 0
        for row in rows:
            if row["local_path"] in used_paths or not Path(row["local_path"]).exists():
                continue
            tags = set(json.loads(row.get("keywords_json") or "[]"))
            score = len(kw_lower & tags)
            if score > best_score:
                best_score = score
                best = row
        if best:
            best["license_verified"] = bool(best.get("license_verified"))
            best["keywords"] = json.loads(best.get("keywords_json") or "[]")
        return best

    def collect_for_scenes(
        self,
        scenes: List[SceneSpec],
        work_dir: Path,
        *,
        source_mode: str = "wikimedia",  # wikimedia | auto | pexels | local | procedural
        seed: int = 42,
        allow_procedural_fallback: Optional[bool] = None,
        enforce_resource_limits: bool = True,
    ) -> List[Dict[str, Any]]:
        bg_dir = Path(work_dir) / "backgrounds"
        bg_dir.mkdir(parents=True, exist_ok=True)
        sources: List[Dict[str, Any]] = []
        used_paths: set[str] = set()
        mode = (source_mode or self.settings.visual_provider or "wikimedia").lower()
        proc_fallback = (
            self.settings.allow_procedural_fallback
            if allow_procedural_fallback is None
            else allow_procedural_fallback
        )

        if mode == "wikimedia" and not self.settings.wikimedia_enabled and not proc_fallback:
            raise VisualAssetsUnavailableError("WIKIMEDIA_ENABLED=false and ALLOW_PROCEDURAL_FALLBACK=false.")

        if mode == "pexels" and not (self.settings.pexels_enabled and self.pexels.is_configured()) and not proc_fallback:
            raise VisualAssetsUnavailableError(
                "Pexels is disabled or PEXELS_API_KEY is missing. Use VISUAL_PROVIDER=wikimedia (no key required)."
            )

        for scene in scenes:
            if enforce_resource_limits:
                ok, reason, _ = check_critical_thresholds(
                    critical_min_available_ram_mb=self.settings.critical_min_available_ram_mb,
                    min_free_disk_mb=self.settings.min_free_disk_mb,
                    target_dir=self.settings.cache_dir,
                )
                if not ok:
                    raise ResourceGuardError(reason)

            chosen: Optional[Dict[str, Any]] = None

            # 1. Wikimedia Commons keyless primary (bitmap photography first for speed, relevance & smooth Ken Burns)
            if mode in {"wikimedia", "auto"} and self.settings.wikimedia_enabled:
                chosen = self.wikimedia.search_and_download_asset(
                    scene.visual_keywords,
                    exclude_paths=used_paths,
                    prefer_video=False,
                    prefer_unused=True,
                )

            # 2. Optional disabled-by-default Pexels
            if chosen is None and mode in {"pexels", "auto"} and self.settings.pexels_enabled and self.pexels.is_configured():
                for kw in scene.visual_keywords[:2]:
                    clip = self.pexels.search_and_download_vertical_clip(
                        kw, target_width=self.settings.video_width, exclude_paths=used_paths, prefer_unused=True
                    )
                    if clip:
                        chosen = clip
                        break

            # 3. Optional verified local footage
            if chosen is None and mode in {"auto", "local"}:
                chosen = self._match_local(scene.visual_keywords, used_paths)

            # 4. Explicit procedural fallback ONLY
            if chosen is None and (mode == "procedural" or proc_fallback):
                out_png = bg_dir / f"scene_{scene.scene_number:02d}.png"
                meta = generate_background_image(
                    out_png,
                    width=self.settings.video_width,
                    height=self.settings.video_height,
                    style=scene.visual_style,
                    mood=scene.mood,
                    scene_number=scene.scene_number,
                    seed=seed,
                )
                meta["id"] = new_id("ast")
                meta["keywords"] = list(scene.visual_keywords)
                if self.db is not None:
                    meta["id"] = self._persist_asset(meta)
                chosen = meta

            if chosen is None:
                raise VisualAssetsUnavailableError(
                    f"No verified-license visual found for scene {scene.scene_number} "
                    f"(keywords: {scene.visual_keywords}) via provider mode '{mode}'. "
                    "No silent procedural fallback used because ALLOW_PROCEDURAL_FALLBACK=false."
                )

            used_paths.add(chosen["local_path"])
            scene.asset_id = chosen["id"]
            sources.append(
                {
                    "scene_number": scene.scene_number,
                    "asset_id": chosen["id"],
                    "asset_type": chosen["asset_type"],
                    "source_provider": chosen["source_provider"],
                    "local_path": chosen["local_path"],
                    "file_hash": chosen.get("file_hash", ""),
                    "title": chosen.get("title", ""),
                    "creator_name": chosen.get("creator_name", ""),
                    "creator_url": chosen.get("creator_url", ""),
                    "source_url": chosen.get("source_url", ""),
                    "license_name": chosen.get("license_name", "unknown"),
                    "license_url": chosen.get("license_url", ""),
                    "attribution_required": bool(chosen.get("attribution_required", False)),
                    "license_verified": bool(chosen.get("license_verified")),
                    "keywords": scene.visual_keywords,
                }
            )
        return sources
