"""Persistent SQLite LLM usage tracking, response caching, and provider cooldown state."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from core.cost_guard import estimate_cost_usd
from core.security import redact_secrets, sha256_text
from database.db import Database, utc_now_iso
from providers.base_provider import UsageInfo


class UsageTracker:
    """Records real LLM requests, token counts (never fabricated), cache hits, and cooldowns."""

    def __init__(self, db: Database, cache_ttl_hours: int = 168):
        self.db = db
        self.cache_ttl_hours = max(1, cache_ttl_hours)

    @staticmethod
    def build_cache_key(provider: str, model: str, operation: str, prompt: str, system_instruction: str = "") -> str:
        payload = f"{provider}|{model}|{operation}|{system_instruction}|{prompt}"
        return sha256_text(payload)

    def get_cached_response(self, prompt_hash: str) -> Optional[Dict[str, Any]]:
        now_iso = utc_now_iso()
        row = self.db.fetch_one(
            "SELECT response_json, provider, model, operation, expires_at FROM llm_cache WHERE prompt_hash = ?",
            (prompt_hash,),
        )
        if not row:
            return None
        if row["expires_at"] <= now_iso:
            self.db.execute("DELETE FROM llm_cache WHERE prompt_hash = ?", (prompt_hash,))
            return None
        try:
            return {
                "data": json.loads(row["response_json"]),
                "provider": row["provider"],
                "model": row["model"],
                "operation": row["operation"],
            }
        except json.JSONDecodeError:
            self.db.execute("DELETE FROM llm_cache WHERE prompt_hash = ?", (prompt_hash,))
            return None

    def set_cached_response(
        self,
        prompt_hash: str,
        provider: str,
        model: str,
        operation: str,
        response_data: Dict[str, Any],
    ) -> None:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(hours=self.cache_ttl_hours)
        self.db.execute(
            """
            INSERT INTO llm_cache (prompt_hash, provider, model, operation, response_json, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(prompt_hash) DO UPDATE SET
                response_json = excluded.response_json,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at
            """,
            (
                prompt_hash,
                provider,
                model,
                operation,
                json.dumps(response_data, ensure_ascii=False),
                now.isoformat(timespec="seconds"),
                expires.isoformat(timespec="seconds"),
            ),
        )

    def record_attempt(
        self,
        *,
        provider: str,
        model: str,
        operation: str,
        status: str,  # success, failed, cached, blocked
        attempt_number: int = 1,
        usage: Optional[UsageInfo] = None,
        latency_ms: int = 0,
        http_status: Optional[int] = None,
        error_category: str = "",
        error_message: str = "",
        job_id: Optional[str] = None,
        video_id: Optional[str] = None,
        is_cached_hit: bool = False,
        free_tier_confirmed: bool = False,
    ) -> None:
        u = usage or UsageInfo()
        if is_cached_hit:
            est_cost, cost_basis = 0.0, "free_tier"
        elif status == "blocked":
            est_cost, cost_basis = 0.0, "unknown"
        else:
            est_cost, cost_basis = estimate_cost_usd(
                provider=provider,
                model_id=model,
                input_tokens=u.input_tokens,
                output_tokens=u.output_tokens,
                thought_tokens=u.thought_tokens,
                cached_tokens=u.cached_tokens,
                free_tier_confirmed=free_tier_confirmed,
            )

        self.db.execute(
            """
            INSERT INTO llm_usage_logs (
                job_id, video_id, provider, model, operation, attempt_number,
                status, http_status, error_category, error_message,
                input_tokens, output_tokens, thought_tokens, cached_tokens, total_tokens,
                latency_ms, estimated_cost_usd, cost_basis, is_cached_hit, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                video_id,
                provider,
                model,
                operation,
                attempt_number,
                status,
                http_status,
                error_category,
                redact_secrets(error_message)[:500],
                u.input_tokens,
                u.output_tokens,
                u.thought_tokens,
                u.cached_tokens,
                u.total_tokens,
                int(latency_ms),
                est_cost,
                cost_basis,
                1 if is_cached_hit else 0,
                utc_now_iso(),
            ),
        )

    def count_requests_today(
        self,
        provider: Optional[str] = None,
        include_local: bool = False,
        operation_group: str = "text",  # text | tts | all
    ) -> int:
        """Count actual outbound attempts today (retries included; cache hits & blocked excluded).

        Text LLM requests and TTS synthesis requests are tracked separately because cloud providers
        apply independent quotas to text vs audio models.
        """
        clauses = ["date(created_at) = date('now')", "status IN ('success', 'failed')", "is_cached_hit = 0"]
        params: List[Any] = []
        if provider:
            clauses.append("provider = ?")
            params.append(provider)
        elif not include_local:
            clauses.append("provider NOT IN ('template')")
        if operation_group == "text":
            clauses.append("operation != 'tts_synthesis'")
        elif operation_group == "tts":
            clauses.append("operation = 'tts_synthesis'")
        row = self.db.fetch_one(
            f"SELECT COUNT(*) AS c FROM llm_usage_logs WHERE {' AND '.join(clauses)}",
            params,
        )
        return int(row["c"] if row else 0)

    def count_tts_requests_today(
        self,
        provider: Optional[str] = None,
        model_prefix: Optional[str] = None,
    ) -> int:
        clauses = [
            "date(created_at) = date('now')",
            "operation = 'tts_synthesis'",
            "status IN ('success', 'failed')",
            "is_cached_hit = 0",
        ]
        params: List[Any] = []
        if provider:
            clauses.append("provider = ?")
            params.append(provider)
        if model_prefix:
            clauses.append("(model = ? OR model LIKE ?)")
            params.extend([model_prefix, f"{model_prefix}:%"])
        row = self.db.fetch_one(
            f"SELECT COUNT(*) AS c FROM llm_usage_logs WHERE {' AND '.join(clauses)}",
            params,
        )
        return int(row["c"] if row else 0)

    def count_tts_requests_for_video(self, video_or_job_id: str) -> int:
        row = self.db.fetch_one(
            """
            SELECT COUNT(*) AS c FROM llm_usage_logs
            WHERE (video_id = ? OR job_id = ?)
              AND operation = 'tts_synthesis'
              AND status IN ('success', 'failed')
              AND is_cached_hit = 0
            """,
            (video_or_job_id, video_or_job_id),
        )
        return int(row["c"] if row else 0)

    def get_tts_usage_by_model_today(self) -> List[Dict[str, Any]]:
        """Per-model TTS request counts today (normalizing `model:voice` -> `model`)."""
        rows = self.db.fetch_all(
            """
            SELECT model, status, COUNT(*) AS cnt,
                   SUM(COALESCE(input_tokens, 0)) AS in_tok,
                   SUM(COALESCE(output_tokens, 0)) AS out_tok
            FROM llm_usage_logs
            WHERE date(created_at) = date('now')
              AND operation = 'tts_synthesis'
              AND status IN ('success', 'failed')
              AND is_cached_hit = 0
            GROUP BY model, status
            """
        )
        agg: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            base = str(r["model"] or "unknown").split(":", 1)[0]
            slot = agg.setdefault(base, {"model": base, "requests": 0, "success": 0, "failed": 0, "input_tokens": 0, "output_tokens": 0})
            cnt = int(r["cnt"] or 0)
            slot["requests"] += cnt
            if r["status"] == "success":
                slot["success"] += cnt
            else:
                slot["failed"] += cnt
            slot["input_tokens"] += int(r["in_tok"] or 0)
            slot["output_tokens"] += int(r["out_tok"] or 0)
        return sorted(agg.values(), key=lambda x: x["requests"], reverse=True)

    def count_requests_for_video(
        self,
        video_or_job_id: str,
        include_local: bool = False,
        operation_group: str = "text",  # text | tts | all
    ) -> int:
        clauses = [
            "(video_id = ? OR job_id = ?)",
            "status IN ('success', 'failed')",
            "is_cached_hit = 0",
        ]
        params: List[Any] = [video_or_job_id, video_or_job_id]
        if not include_local:
            clauses.append("provider NOT IN ('template')")
        if operation_group == "text":
            clauses.append("operation != 'tts_synthesis'")
        elif operation_group == "tts":
            clauses.append("operation = 'tts_synthesis'")
        row = self.db.fetch_one(
            f"SELECT COUNT(*) AS c FROM llm_usage_logs WHERE {' AND '.join(clauses)}",
            params,
        )
        return int(row["c"] if row else 0)

    def get_summary_today(self) -> Dict[str, Any]:
        """Real aggregated statistics for today with separate text LLM and cloud TTS breakdowns."""
        row = self.db.fetch_one(
            """
            SELECT
                COUNT(*) AS total_rows,
                SUM(CASE WHEN status IN ('success', 'failed') AND is_cached_hit = 0 AND provider != 'template' AND operation != 'tts_synthesis' THEN 1 ELSE 0 END) AS api_requests,
                SUM(CASE WHEN status IN ('success', 'failed') AND is_cached_hit = 0 AND operation = 'tts_synthesis' THEN 1 ELSE 0 END) AS tts_requests,
                SUM(CASE WHEN status = 'success' AND is_cached_hit = 0 THEN 1 ELSE 0 END) AS successful_requests,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_requests,
                SUM(CASE WHEN is_cached_hit = 1 THEN 1 ELSE 0 END) AS cache_hits,
                SUM(CASE WHEN status = 'blocked' THEN 1 ELSE 0 END) AS blocked_requests,
                SUM(COALESCE(input_tokens, 0)) AS input_tokens,
                SUM(COALESCE(output_tokens, 0)) AS output_tokens,
                SUM(CASE WHEN operation != 'tts_synthesis' THEN COALESCE(input_tokens, 0) ELSE 0 END) AS text_input_tokens,
                SUM(CASE WHEN operation != 'tts_synthesis' THEN COALESCE(output_tokens, 0) ELSE 0 END) AS text_output_tokens,
                SUM(CASE WHEN operation = 'tts_synthesis' THEN COALESCE(input_tokens, 0) ELSE 0 END) AS tts_input_tokens,
                SUM(CASE WHEN operation = 'tts_synthesis' THEN COALESCE(output_tokens, 0) ELSE 0 END) AS tts_output_tokens,
                SUM(COALESCE(thought_tokens, 0)) AS thought_tokens,
                SUM(COALESCE(total_tokens, 0)) AS total_tokens,
                SUM(CASE WHEN input_tokens IS NOT NULL THEN 1 ELSE 0 END) AS token_reported_count,
                AVG(CASE WHEN status = 'success' AND is_cached_hit = 0 AND provider != 'template' THEN latency_ms ELSE NULL END) AS avg_latency_ms,
                SUM(CASE WHEN estimated_cost_usd IS NOT NULL THEN estimated_cost_usd ELSE 0.0 END) AS estimated_cost_usd,
                SUM(CASE WHEN estimated_cost_usd IS NOT NULL AND status = 'success' AND provider != 'template' THEN 1 ELSE 0 END) AS priced_count
            FROM llm_usage_logs
            WHERE date(created_at) = date('now')
            """
        )
        data = dict(row) if row else {}
        return {
            "api_requests": int(data.get("api_requests") or 0),
            "tts_requests": int(data.get("tts_requests") or 0),
            "total_outbound_requests": int((data.get("api_requests") or 0) + (data.get("tts_requests") or 0)),
            "successful_requests": int(data.get("successful_requests") or 0),
            "failed_requests": int(data.get("failed_requests") or 0),
            "cache_hits": int(data.get("cache_hits") or 0),
            "blocked_requests": int(data.get("blocked_requests") or 0),
            "input_tokens": int(data.get("input_tokens") or 0),
            "output_tokens": int(data.get("output_tokens") or 0),
            "text_input_tokens": int(data.get("text_input_tokens") or 0),
            "text_output_tokens": int(data.get("text_output_tokens") or 0),
            "tts_input_tokens": int(data.get("tts_input_tokens") or 0),
            "tts_output_tokens": int(data.get("tts_output_tokens") or 0),
            "thought_tokens": int(data.get("thought_tokens") or 0),
            "total_tokens": int(data.get("total_tokens") or 0),
            "token_reported_count": int(data.get("token_reported_count") or 0),
            "avg_latency_ms": round(float(data.get("avg_latency_ms") or 0.0), 1),
            "estimated_cost_usd": round(float(data.get("estimated_cost_usd") or 0.0), 6)
            if (data.get("priced_count") or 0) > 0
            else None,
        }

    def get_recent_logs(self, limit: int = 50, provider: Optional[str] = None) -> List[Dict[str, Any]]:
        if provider and provider != "ALL":
            return self.db.fetch_all(
                "SELECT * FROM llm_usage_logs WHERE provider = ? ORDER BY id DESC LIMIT ?",
                (provider, max(1, min(limit, 500))),
            )
        return self.db.fetch_all(
            "SELECT * FROM llm_usage_logs ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 500)),),
        )

    # --- Provider health & cooldown ---
    def mark_provider_success(self, provider: str, latency_ms: int) -> None:
        self.db.execute(
            """
            INSERT INTO provider_health (
                provider, status, consecutive_failures, cooldown_until,
                last_error_category, last_error_message, last_latency_ms, last_checked_at
            ) VALUES (?, 'healthy', 0, NULL, '', '', ?, ?)
            ON CONFLICT(provider) DO UPDATE SET
                status = 'healthy',
                consecutive_failures = 0,
                cooldown_until = NULL,
                last_error_category = '',
                last_error_message = '',
                last_latency_ms = excluded.last_latency_ms,
                last_checked_at = excluded.last_checked_at
            """,
            (provider, int(latency_ms), utc_now_iso()),
        )

    def mark_provider_failure(
        self,
        provider: str,
        error_category: str,
        error_message: str,
        cooldown_seconds: int = 0,
    ) -> None:
        existing = self.db.fetch_one(
            "SELECT consecutive_failures FROM provider_health WHERE provider = ?",
            (provider,),
        )
        failures = (int(existing["consecutive_failures"]) if existing else 0) + 1
        cooldown_until = None
        status = "degraded"
        if cooldown_seconds > 0:
            cooldown_until = (
                datetime.now(timezone.utc) + timedelta(seconds=cooldown_seconds)
            ).isoformat(timespec="seconds")
            status = "cooldown"
        self.db.execute(
            """
            INSERT INTO provider_health (
                provider, status, consecutive_failures, cooldown_until,
                last_error_category, last_error_message, last_latency_ms, last_checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
            ON CONFLICT(provider) DO UPDATE SET
                status = excluded.status,
                consecutive_failures = excluded.consecutive_failures,
                cooldown_until = excluded.cooldown_until,
                last_error_category = excluded.last_error_category,
                last_error_message = excluded.last_error_message,
                last_checked_at = excluded.last_checked_at
            """,
            (provider, status, failures, cooldown_until, error_category, redact_secrets(error_message)[:400], utc_now_iso()),
        )

    def is_in_cooldown(self, provider: str) -> Optional[str]:
        row = self.db.fetch_one(
            "SELECT cooldown_until FROM provider_health WHERE provider = ?",
            (provider,),
        )
        if not row or not row.get("cooldown_until"):
            return None
        if row["cooldown_until"] > utc_now_iso():
            return row["cooldown_until"]
        return None

    def get_provider_health(self, provider: str) -> Dict[str, Any]:
        row = self.db.fetch_one("SELECT * FROM provider_health WHERE provider = ?", (provider,))
        return row or {
            "provider": provider,
            "status": "unknown",
            "consecutive_failures": 0,
            "cooldown_until": None,
            "last_error_category": "",
            "last_error_message": "",
            "last_latency_ms": None,
            "last_checked_at": None,
        }
