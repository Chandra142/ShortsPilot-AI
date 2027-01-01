"""Security, secret redaction, safe path handling, and rotating logging helpers."""

from __future__ import annotations

import hashlib
import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Iterable, List, Optional

_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),  # Google API keys
    re.compile(r"gsk_[0-9A-Za-z]{20,}"),  # Groq API keys
    re.compile(r"ya29\.[0-9A-Za-z_\-\.]{20,}"),  # Google OAuth access tokens
    re.compile(r"(?i)(api[_-]?key|x-goog-api-key|authorization|bearer|token|secret)(\s*[:=]\s*)(['\"]?)([A-Za-z0-9_\-\.]{10,})\3"),
]

_KNOWN_SECRETS: List[str] = []


def register_secrets(secrets: Iterable[str]) -> None:
    """Register secret strings so logs and error messages automatically redact them."""
    for s in secrets:
        clean = (s or "").strip()
        if len(clean) >= 6 and clean not in _KNOWN_SECRETS:
            _KNOWN_SECRETS.append(clean)


def redact_secrets(text: str, extra_secrets: Optional[Iterable[str]] = None) -> str:
    """Mask API keys, OAuth tokens, and registered secrets in any string."""
    if not text:
        return ""
    result = str(text)
    candidates = list(_KNOWN_SECRETS)
    if extra_secrets:
        candidates.extend(s for s in extra_secrets if s and len(s) >= 6)
    for secret in sorted(set(candidates), key=len, reverse=True):
        result = result.replace(secret, "[REDACTED]")
    result = _SECRET_PATTERNS[0].sub("[REDACTED_GEMINI_KEY]", result)
    result = _SECRET_PATTERNS[1].sub("[REDACTED_GROQ_KEY]", result)
    result = _SECRET_PATTERNS[2].sub("[REDACTED_OAUTH_TOKEN]", result)
    result = _SECRET_PATTERNS[3].sub(r"\1\2[REDACTED]", result)
    return result


def mask_key(value: str) -> str:
    """Return UI-safe masked preview of a credential."""
    clean = (value or "").strip()
    if not clean:
        return "Not set"
    if len(clean) <= 8:
        return "****"
    return f"{clean[:4]}••••{clean[-4:]}"


class RedactingFilter(logging.Filter):
    """Logging filter that strips API keys and tokens from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            formatted = record.getMessage()
        except Exception:
            formatted = str(record.msg)
        record.msg = redact_secrets(formatted)
        record.args = ()
        return True


def get_logger(name: str, log_dir: Optional[Path] = None) -> logging.Logger:
    """Return a logger with secret redaction and optional rotating file output."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        redactor = RedactingFilter()
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        stream_handler.addFilter(redactor)
        logger.addHandler(stream_handler)
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_dir / "shortspilot.log",
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            file_handler.addFilter(redactor)
            logger.addHandler(file_handler)
    return logger


def ensure_safe_path(base_dir: Path, target_path: Path) -> Path:
    """Ensure target_path resolves strictly inside base_dir (blocks path traversal)."""
    base_resolved = base_dir.resolve()
    target_resolved = target_path.resolve()
    try:
        target_resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError(f"Unsafe path outside allowed directory: {target_path}") from exc
    return target_resolved


def sanitize_filename(name: str, fallback: str = "file") -> str:
    """Strip unsafe filename characters while keeping Unicode letters safe."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .")
    return cleaned[:100] if cleaned else fallback


def validate_upload_file(filename: str, size_bytes: int, allowed_exts: set[str], max_mb: int) -> None:
    """Validate uploaded file extension and size limit."""
    ext = Path(filename).suffix.lower()
    if ext not in allowed_exts:
        raise ValueError(f"Unsupported file extension '{ext}'. Allowed: {sorted(allowed_exts)}")
    max_bytes = max_mb * 1024 * 1024
    if size_bytes <= 0:
        raise ValueError("Uploaded file is empty.")
    if size_bytes > max_bytes:
        raise ValueError(f"File exceeds maximum allowed size of {max_mb} MB.")


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 hex digest streaming from disk without loading file into RAM."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    """Compute SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_local_url(url: str) -> bool:
    """Check whether a URL targets loopback only (for Ollama safety)."""
    lowered = (url or "").strip().lower()
    return (
        lowered.startswith("http://127.0.0.1")
        or lowered.startswith("http://localhost")
        or lowered.startswith("http://[::1]")
    )
