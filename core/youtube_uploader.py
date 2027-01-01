"""Optional official YouTube Data API v3 desktop OAuth client and resumable uploader.

Safety guarantees:
- Official Google OAuth desktop flow ONLY (no cookies, no unofficial APIs, no password storage).
- Always explicitly sets `privacyStatus='private'` unless user explicitly confirms public/scheduled.
- Prevents duplicate uploads via idempotency keys & SQLite reconciliation.
- Never runs live uploads automatically during development or tests.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from config import Settings
from core.scheduler import validate_future_publish_time
from core.security import redact_secrets
from database.db import Database, new_id, utc_now_iso

YOUTUBE_MANAGE_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
YOUTUBE_ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    YOUTUBE_MANAGE_SCOPE,
    YOUTUBE_ANALYTICS_SCOPE,
]


@dataclass
class YouTubeStatus:
    connected: bool
    library_installed: bool
    client_secret_present: bool
    token_present: bool
    channel_title: str = ""
    channel_id: str = ""
    channel_handle: str = ""
    token_expired: bool = False
    manage_scope_present: bool = False
    analytics_scope_present: bool = False
    message: str = ""


def _optional_imports_available() -> bool:
    try:
        import googleapiclient.discovery  # noqa: F401
        import google_auth_oauthlib.flow  # noqa: F401
        from google.oauth2.credentials import Credentials  # noqa: F401
        return True
    except ImportError:
        return False


class YouTubeUploader:
    """Manages official YouTube OAuth connection, resumable private uploads, and scheduling."""

    def __init__(self, settings: Settings, db: Database, service_factory: Any = None):
        self.settings = settings
        self.db = db
        self._service_factory = service_factory

    def get_status(self) -> YouTubeStatus:
        lib_ok = _optional_imports_available()
        secret_ok = self.settings.youtube_client_secrets_path.exists()
        token_ok = self.settings.youtube_token_path.exists()
        if not lib_ok:
            return YouTubeStatus(
                False, False, secret_ok, token_ok,
                message="Optional YouTube libraries not installed (pip install -r requirements-optional.txt).",
            )
        if not secret_ok:
            return YouTubeStatus(
                False, True, False, token_ok,
                message="OAuth client_secret.json not found in secrets/.",
            )
        if not token_ok:
            return YouTubeStatus(
                False, True, True, False,
                message="YouTube account not connected yet.",
            )
        channel_title = self.db.get_setting("youtube_channel_title", "") or ""
        channel_id = self.db.get_setting("youtube_channel_id", "") or ""
        channel_handle = self.db.get_setting("youtube_channel_handle", "") or ""
        expired, exp_msg = self.check_token_health()
        if expired:
            return YouTubeStatus(
                False, True, True, True,
                channel_title=channel_title,
                channel_id=channel_id,
                channel_handle=channel_handle,
                token_expired=True,
                message=exp_msg,
            )
        has_analytics = self.has_analytics_scope()
        has_manage = self.has_manage_scope()
        missing = []
        if not has_manage:
            missing.append("youtube.force-ssl (scheduling existing videos)")
        if not has_analytics:
            missing.append("yt-analytics.readonly (Analytics API v2)")
        msg = (
            "Connected."
            if not missing
            else "Connected (reauthorize to add: " + ", ".join(missing) + ")."
        )
        return YouTubeStatus(
            True, True, True, True,
            channel_title=channel_title,
            channel_id=channel_id,
            channel_handle=channel_handle,
            token_expired=False,
            manage_scope_present=has_manage,
            analytics_scope_present=has_analytics,
            message=msg,
        )

    def _token_scopes(self) -> set[str]:
        token_path = self.settings.youtube_token_path
        if not token_path.exists():
            return set()
        try:
            raw = json.loads(token_path.read_text(encoding="utf-8"))
        except Exception:
            return set()
        scopes = raw.get("scopes") or []
        if isinstance(scopes, str):
            scopes = scopes.split()
        return {str(s).strip() for s in scopes if str(s).strip()}

    def has_manage_scope(self) -> bool:
        """Check locally whether stored token can call videos.update / playlist APIs."""
        scopes = self._token_scopes()
        return bool(
            scopes
            & {
                YOUTUBE_MANAGE_SCOPE,
                "https://www.googleapis.com/auth/youtube",
                "https://www.googleapis.com/auth/youtubepartner",
            }
        )

    def has_analytics_scope(self) -> bool:
        """Check locally whether the stored OAuth token includes yt-analytics.readonly."""
        return YOUTUBE_ANALYTICS_SCOPE in self._token_scopes()

    def _load_credentials(self, requested_scopes: Optional[list[str]] = None) -> Any:
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        token_path = self.settings.youtube_token_path
        if not token_path.exists():
            raise RuntimeError("YouTube account not connected. Run OAuth connection from Settings.")
        raw = json.loads(token_path.read_text(encoding="utf-8"))
        stored_scopes = raw.get("scopes") or requested_scopes or YOUTUBE_SCOPES
        creds = Credentials.from_authorized_user_file(str(token_path), stored_scopes)
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                token_path.write_text(creds.to_json(), encoding="utf-8")
            except RefreshError as exc:
                self.db.set_setting("youtube_token_refresh_error", redact_secrets(str(exc))[:200])
                raise RuntimeError(
                    "YouTube authorization expired or was revoked — please click Reconnect YouTube."
                ) from exc
            self.db.set_setting("youtube_token_refresh_error", "")
        return creds

    def verify_or_refresh_token(self) -> tuple[bool, str]:
        """Actively attempt OAuth refresh if expired, clearing or recording refresh errors safely."""
        if not self.settings.youtube_token_path.exists():
            return False, "YouTube account not connected."
        if not _optional_imports_available():
            return False, "YouTube libraries not installed."
        try:
            self._load_credentials()
            return True, "OAuth token valid."
        except Exception as exc:
            return False, redact_secrets(str(exc))[:250]

    def check_token_health(self) -> tuple[bool, str]:
        """Inspect stored OAuth token expiry and prior refresh failures locally without exposing secrets."""
        last_refresh_err = (self.db.get_setting("youtube_token_refresh_error", "") or "").strip()
        if last_refresh_err:
            return True, "YouTube authorization expired or was revoked — please reconnect your account."
        token_path = self.settings.youtube_token_path
        if not token_path.exists():
            return True, "YouTube account not connected."
        try:
            raw = json.loads(token_path.read_text(encoding="utf-8"))
        except Exception:
            return True, "Stored YouTube authorization is unreadable — please reconnect."
        has_refresh = bool(raw.get("refresh_token"))
        expiry_raw = raw.get("expiry")
        if not expiry_raw:
            return (False, "Connected.") if has_refresh else (True, "Missing refresh token — please reconnect.")
        try:
            from datetime import datetime, timezone
            exp_dt = datetime.fromisoformat(str(expiry_raw).replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt <= datetime.now(timezone.utc) and not has_refresh:
                return True, "YouTube authorization expired — please reconnect your account."
        except ValueError:
            pass
        return False, "Connected."

    def _build_service(self) -> Any:
        if self._service_factory is not None:
            return self._service_factory()
        if not _optional_imports_available():
            raise RuntimeError("Install optional packages: pip install -r requirements-optional.txt")
        from googleapiclient.discovery import build

        creds = self._load_credentials()
        return build("youtube", "v3", credentials=creds, cache_discovery=False)

    def build_analytics_service(self) -> Any:
        """Build official YouTube Analytics API v2 client if yt-analytics.readonly is granted."""
        if not self.has_analytics_scope():
            raise PermissionError(
                "Stored YouTube OAuth token lacks yt-analytics.readonly scope. Reauthorize to enable Analytics API v2."
            )
        if not _optional_imports_available():
            raise RuntimeError("Install optional packages: pip install -r requirements-optional.txt")
        from googleapiclient.discovery import build

        creds = self._load_credentials()
        return build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)

    def create_or_get_playlist(
        self, title: str, description: str = "", privacy_status: str = "private"
    ) -> Optional[str]:
        """Find or create an official YouTube playlist for connecting multi-part series."""
        service = self._build_service()
        clean_title = (title or "").strip()[:150]
        if not clean_title:
            return None
        resp = service.playlists().list(part="snippet", mine=True, maxResults=50).execute()
        for item in resp.get("items") or []:
            if str((item.get("snippet") or {}).get("title", "")).strip().lower() == clean_title.lower():
                return str(item.get("id", "")) or None
        created = service.playlists().insert(
            part="snippet,status",
            body={
                "snippet": {"title": clean_title, "description": (description or "")[:4900]},
                "status": {"privacyStatus": privacy_status if privacy_status in {"private", "unlisted", "public"} else "private"},
            },
        ).execute()
        return str(created.get("id", "")) or None

    def add_video_to_playlist(self, playlist_id: str, youtube_video_id: str) -> bool:
        """Add an uploaded YouTube video to an existing playlist (idempotent best-effort check)."""
        if not playlist_id or not youtube_video_id:
            return False
        service = self._build_service()
        items = service.playlistItems().list(part="snippet", playlistId=playlist_id, maxResults=50).execute().get("items") or []
        for it in items:
            rid = ((it.get("snippet") or {}).get("resourceId") or {}).get("videoId")
            if rid == youtube_video_id:
                return True
        service.playlistItems().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {"kind": "youtube#video", "videoId": youtube_video_id},
                }
            },
        ).execute()
        return True

    def connect_desktop_oauth(self, expected_handle: str = "") -> Dict[str, Any]:
        """Interactive desktop OAuth flow (user completes Google consent in browser)."""
        if not _optional_imports_available():
            raise RuntimeError("Install optional packages: pip install -r requirements-optional.txt")
        if not self.settings.youtube_client_secrets_path.exists():
            raise FileNotFoundError(
                f"Place Google Cloud OAuth client file at {self.settings.youtube_client_secrets_path}"
            )
        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(
            str(self.settings.youtube_client_secrets_path), YOUTUBE_SCOPES
        )
        creds = flow.run_local_server(port=0, open_browser=True)
        self.settings.youtube_token_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings.youtube_token_path.write_text(creds.to_json(), encoding="utf-8")
        self.db.set_setting("youtube_token_refresh_error", "")
        try:
            return self.verify_channel_identity(expected_handle=expected_handle)
        except Exception:
            # Do not keep a token stored for the wrong YouTube channel!
            self.disconnect()
            raise

    def verify_channel_identity(self, expected_handle: str = "") -> Dict[str, Any]:
        service = self._build_service()
        resp = service.channels().list(part="snippet", mine=True).execute()
        items = resp.get("items") or []
        if not items:
            raise RuntimeError("Connected Google account has no YouTube channel.")
        ch = items[0]
        cid = str(ch.get("id", ""))
        snippet = ch.get("snippet") or {}
        title = str(snippet.get("title", ""))
        custom_url = str(snippet.get("customUrl", "")).strip()
        handle_match = True
        if expected_handle:
            norm_exp = expected_handle.strip().lower().lstrip("@")
            norm_got = custom_url.lower().lstrip("@")
            handle_match = (norm_got == norm_exp)
            if not handle_match:
                raise ValueError(
                    f"Channel handle mismatch: authenticated '{custom_url or title}' ({cid}), "
                    f"expected '@{norm_exp}'. Disconnected for safety."
                )
        self.db.set_setting("youtube_channel_id", cid)
        self.db.set_setting("youtube_channel_title", title)
        self.db.set_setting("youtube_channel_handle", custom_url)
        return {
            "channel_id": cid,
            "channel_title": title,
            "channel_handle": custom_url,
            "handle_match": handle_match,
        }

    def disconnect(self) -> None:
        if self.settings.youtube_token_path.exists():
            self.settings.youtube_token_path.unlink(missing_ok=True)
        self.db.set_setting("youtube_channel_id", "")
        self.db.set_setting("youtube_channel_title", "")
        self.db.set_setting("youtube_channel_handle", "")
        self.db.set_setting("youtube_token_refresh_error", "")

    def schedule_existing_video(
        self,
        video_id: str,
        *,
        scheduled_publish_at_utc: str,
        explicit_user_approval: bool = False,
    ) -> Dict[str, Any]:
        """Schedule an already-uploaded PRIVATE video via official videos.update(part='status').

        Requires youtube.force-ssl (or youtube/youtubepartner) scope per Google docs.
        Fetches current status first so existing disclosure fields are preserved.
        """
        if not explicit_user_approval:
            raise PermissionError("Explicit approval is required before scheduling a YouTube video.")
        if self._service_factory is None and not self.has_manage_scope():
            raise PermissionError(
                "Stored YouTube OAuth token lacks youtube.force-ssl scope required by videos.update. "
                "Reauthorize YouTube to schedule existing uploaded videos."
            )
        video = self.db.fetch_one("SELECT * FROM videos WHERE id = ?", (video_id,))
        if not video:
            raise ValueError(f"Video not found: {video_id}")
        if video["status"] not in {"APPROVED", "UPLOADED_PRIVATE"}:
            raise ValueError(f"Video must be APPROVED or UPLOADED_PRIVATE to schedule (status={video['status']}).")
        if video["quality_status"] == "FAIL":
            raise ValueError("Cannot schedule video with critical quality check FAILures.")
        if video.get("series_id") and video.get("part_number") and int(video["part_number"]) > 1:
            from core.series_manager import SeriesManager
            ok_ord, ord_msg = SeriesManager(self.db).can_publish_episode(video["series_id"], int(video["part_number"]))
            if not ok_ord:
                raise ValueError(ord_msg)

        ok, msg = validate_future_publish_time(scheduled_publish_at_utc)
        if not ok:
            raise ValueError(msg)

        upl = self.db.fetch_one(
            "SELECT * FROM upload_records WHERE video_id = ? AND youtube_video_id IS NOT NULL ORDER BY updated_at DESC LIMIT 1",
            (video_id,),
        )
        if not upl or not upl.get("youtube_video_id"):
            raise ValueError(f"No uploaded YouTube video ID found for {video_id}.")
        yt_id = str(upl["youtube_video_id"])

        service = self._build_service()
        cur_resp = service.videos().list(part="status", id=yt_id).execute()
        items = cur_resp.get("items") or []
        if not items:
            raise ValueError(f"YouTube video {yt_id} not found.")
        cur_status = items[0].get("status") or {}
        if str(cur_status.get("privacyStatus") or "").lower() != "private":
            raise ValueError(f"YouTube video {yt_id} must be private to schedule publishAt.")

        new_status_body = {
            "privacyStatus": "private",
            "publishAt": scheduled_publish_at_utc,
            "selfDeclaredMadeForKids": bool(cur_status.get("selfDeclaredMadeForKids", upl.get("made_for_kids", 0))),
            "containsSyntheticMedia": bool(cur_status.get("containsSyntheticMedia", upl.get("altered_content_disclosure", 1))),
        }
        service.videos().update(part="status", body={"id": yt_id, "status": new_status_body}).execute()
        now_iso = utc_now_iso()
        self.db.execute(
            "UPDATE upload_records SET status='SCHEDULED', scheduled_publish_at_utc=?, updated_at=? WHERE id=?",
            (scheduled_publish_at_utc, now_iso, upl["id"]),
        )
        self.db.execute(
            "UPDATE videos SET status='SCHEDULED', updated_at=? WHERE id=?",
            (now_iso, video_id),
        )
        if video.get("series_id"):
            from core.series_manager import SeriesManager
            SeriesManager(self.db).mark_episode_uploaded(
                video_id=video_id, youtube_video_id=yt_id, status="SCHEDULED", scheduled_date=scheduled_publish_at_utc
            )
        return {
            "status": "SCHEDULED",
            "youtube_video_id": yt_id,
            "scheduled_publish_at_utc": scheduled_publish_at_utc,
        }

    def build_upload_preview(self, video_id: str, *, visibility: str = "private") -> Dict[str, Any]:
        video = self.db.fetch_one("SELECT * FROM videos WHERE id = ?", (video_id,))
        if not video:
            raise ValueError(f"Video not found: {video_id}")
        hashtags = json.loads(video.get("hashtags_json") or "[]")
        tags = [t.lstrip("#") for t in hashtags][:15]
        sources = json.loads(video.get("sources_json") or "[]")
        idem_key = f"yt_upload:{video_id}"
        existing = self.db.fetch_one("SELECT id, status, youtube_video_id FROM upload_records WHERE idempotency_key = ?", (idem_key,))
        vp = Path(video.get("video_path") or "")
        return {
            "video_id": video_id,
            "status": video["status"],
            "quality_status": video["quality_status"],
            "is_offline_demo": video["script_provider"] == "manual" and video["tts_provider"] == "espeak",
            "video_path": str(vp),
            "file_exists": vp.exists(),
            "file_size_mb": round(vp.stat().st_size / (1024 * 1024), 2) if vp.exists() else 0.0,
            "duration_seconds": video["duration_seconds"],
            "resolution": f"{video['width']}x{video['height']}",
            "fps": video["fps"],
            "title": str(video["title"])[:100],
            "description": str(video["description"])[:4900],
            "hashtags": hashtags,
            "tags": tags,
            "category_id": "27",
            "default_language": "hi",
            "visibility": visibility,
            "made_for_kids": False,
            "altered_content_disclosure": True,
            "sources_count": len(sources),
            "already_uploaded": bool(existing and existing["status"] in {"UPLOADED_PRIVATE", "SCHEDULED", "PUBLISHED"}),
            "existing_upload": existing,
        }

    def verify_uploaded_video(self, youtube_video_id: str) -> Dict[str, Any]:
        service = self._build_service()
        resp = service.videos().list(part="snippet,status,processingDetails", id=youtube_video_id).execute()
        items = resp.get("items") or []
        if not items:
            return {"found": False, "youtube_video_id": youtube_video_id}
        item = items[0]
        st_obj = item.get("status") or {}
        proc = item.get("processingDetails") or {}
        return {
            "found": True,
            "youtube_video_id": youtube_video_id,
            "title": (item.get("snippet") or {}).get("title", ""),
            "upload_status": st_obj.get("uploadStatus", ""),
            "privacy_status": st_obj.get("privacyStatus", ""),
            "made_for_kids": st_obj.get("selfDeclaredMadeForKids"),
            "processing_status": proc.get("processingStatus", ""),
            "studio_url": f"https://studio.youtube.com/video/{youtube_video_id}/edit",
            "watch_url": f"https://www.youtube.com/shorts/{youtube_video_id}",
        }

    def upload_video(
        self,
        video_id: str,
        *,
        visibility: str = "private",
        scheduled_publish_at_utc: Optional[str] = None,
        explicit_user_approval: bool = False,
        altered_content_disclosure: bool = True,
        made_for_kids: bool = False,
    ) -> Dict[str, Any]:
        """Upload an APPROVED video using explicit visibility and idempotency protection."""
        if not explicit_user_approval:
            raise PermissionError("Explicit user approval is required before uploading any video to YouTube.")

        video = self.db.fetch_one("SELECT * FROM videos WHERE id = ?", (video_id,))
        if not video:
            raise ValueError(f"Video not found: {video_id}")
        if video["status"] not in {"APPROVED", "UPLOADED_PRIVATE", "SCHEDULED"}:
            raise ValueError(f"Video must be APPROVED before upload (current status: {video['status']}).")
        if video["quality_status"] == "FAIL":
            raise ValueError("Cannot upload video with critical quality check FAILures.")

        # Enforce strict multi-part series order (never publish Part 2 before Part 1)
        if video.get("series_id") and video.get("part_number") and int(video["part_number"]) > 1:
            from core.series_manager import SeriesManager
            ok_ord, ord_msg = SeriesManager(self.db).can_publish_episode(video["series_id"], int(video["part_number"]))
            if not ok_ord:
                raise ValueError(ord_msg)

        vis = (visibility or "private").strip().lower()
        if vis not in {"private", "unlisted", "public"}:
            raise ValueError(f"Invalid visibility: {vis}")
        if scheduled_publish_at_utc:
            ok, msg = validate_future_publish_time(scheduled_publish_at_utc)
            if not ok:
                raise ValueError(msg)
            # YouTube requires privacyStatus='private' when scheduling via publishAt.
            vis = "private"

        idem_key = f"yt_upload:{video_id}"
        existing = self.db.fetch_one(
            "SELECT * FROM upload_records WHERE idempotency_key = ?", (idem_key,)
        )
        if existing and existing["status"] in {"UPLOADED_PRIVATE", "SCHEDULED", "PUBLISHED"}:
            return {
                "status": "SKIPPED_ALREADY_UPLOADED",
                "youtube_video_id": existing.get("youtube_video_id"),
                "upload_record_id": existing["id"],
            }

        video_path = Path(video["video_path"])
        if not video_path.exists():
            raise FileNotFoundError(f"Video file missing: {video_path}")

        tags = [t.lstrip("#") for t in json.loads(video.get("hashtags_json") or "[]")][:15]
        meta_obj = json.loads(video.get("metadata_json") or "{}")
        vid_lang = "en" if str(meta_obj.get("language") or "hi").lower() == "en" else "hi"
        body: Dict[str, Any] = {
            "snippet": {
                "title": str(video["title"])[:100],
                "description": str(video["description"])[:4900],
                "tags": tags,
                "categoryId": "27",
                "defaultLanguage": vid_lang,
                "defaultAudioLanguage": vid_lang,
            },
            "status": {
                "privacyStatus": vis,
                "selfDeclaredMadeForKids": bool(made_for_kids),
                "containsSyntheticMedia": bool(altered_content_disclosure),
            },
        }
        if scheduled_publish_at_utc:
            body["status"]["publishAt"] = scheduled_publish_at_utc

        rec_id = existing["id"] if existing else new_id("upl")
        now_iso = utc_now_iso()
        total_bytes = video_path.stat().st_size
        if existing:
            self.db.execute(
                "UPDATE upload_records SET status = 'UPLOADING', updated_at = ? WHERE id = ?",
                (now_iso, rec_id),
            )
        else:
            self.db.execute(
                """
                INSERT INTO upload_records (
                    id, video_id, idempotency_key, visibility, scheduled_publish_at_utc,
                    altered_content_disclosure, made_for_kids, status, total_bytes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'UPLOADING', ?, ?, ?)
                """,
                (
                    rec_id, video_id, idem_key, vis, scheduled_publish_at_utc,
                    1 if altered_content_disclosure else 0, 1 if made_for_kids else 0,
                    total_bytes, now_iso, now_iso,
                ),
            )

        try:
            service = self._build_service()
            from googleapiclient.http import MediaFileUpload

            media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True, chunksize=2 * 1024 * 1024)
            req = service.videos().insert(part="snippet,status", body=body, media_body=media)
            response = None
            while response is None:
                status, response = req.next_chunk()
                if status is not None:
                    self.db.execute(
                        "UPDATE upload_records SET bytes_uploaded = ?, updated_at = ? WHERE id = ?",
                        (int(status.resumable_progress), utc_now_iso(), rec_id),
                    )
            yt_id = str(response.get("id", ""))
            new_state = "SCHEDULED" if scheduled_publish_at_utc else ("PUBLISHED" if vis == "public" else "UPLOADED_PRIVATE")
            self.db.execute(
                """
                UPDATE upload_records
                SET youtube_video_id = ?, status = ?, bytes_uploaded = ?, response_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (yt_id, new_state, total_bytes, json.dumps(response, ensure_ascii=False), utc_now_iso(), rec_id),
            )
            self.db.execute(
                "UPDATE videos SET status = ?, updated_at = ? WHERE id = ?",
                (new_state, utc_now_iso(), video_id),
            )
            if video.get("series_id"):
                from core.series_manager import SeriesManager
                ep_status = "SCHEDULED" if scheduled_publish_at_utc else ("PUBLISHED" if vis == "public" else "UPLOADED")
                SeriesManager(self.db).mark_episode_uploaded(
                    video_id=video_id,
                    youtube_video_id=yt_id,
                    status=ep_status,
                    scheduled_date=scheduled_publish_at_utc,
                )
            return {
                "status": new_state,
                "youtube_video_id": yt_id,
                "upload_record_id": rec_id,
                "visibility": vis,
            }
        except Exception as exc:
            safe_err = redact_secrets(str(exc))
            self.db.execute(
                "UPDATE upload_records SET status = 'FAILED', error_message = ?, updated_at = ? WHERE id = ?",
                (safe_err[:500], utc_now_iso(), rec_id),
            )
            raise
