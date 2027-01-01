"""Security primitives: Argon2id, Fernet credential encryption, CSRF, rate limiting, safe paths."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from backend.config import get_backend_settings

_HASHER = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)

_SECRET_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"GOCSPX-[0-9A-Za-z\-_]{12,}"),
    re.compile(r"ya29\.[0-9A-Za-z\-_\.]{16,}"),
    re.compile(r"1//[0-9A-Za-z\-_]{16,}"),
    re.compile(r"gsk_[0-9A-Za-z]{20,}"),
)


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def hash_opaque_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def _derive_fernet_key(secret: str) -> bytes:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_secret(plaintext: str, key_material: Optional[str] = None) -> str:
    if not plaintext:
        return ""
    f = Fernet(_derive_fernet_key(key_material or get_backend_settings().encryption_key))
    return f.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, key_material: Optional[str] = None) -> str:
    if not ciphertext:
        return ""
    f = Fernet(_derive_fernet_key(key_material or get_backend_settings().encryption_key))
    try:
        return f.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken:
        return ""


def mask_credential(secret: str) -> str:
    clean = (secret or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "****"
    return f"{clean[:4]}...{clean[-4:]}"


def redact_text(text: str) -> str:
    out = str(text or "")
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest((a or "").encode("utf-8"), (b or "").encode("utf-8"))


def safe_resolve_under_root(candidate_path: str | Path, allowed_roots: list[Path]) -> Optional[Path]:
    """Prevent path traversal by ensuring resolved target lives strictly inside an allowed root."""
    if not candidate_path:
        return None
    try:
        target = Path(candidate_path).resolve()
    except (OSError, ValueError):
        return None
    if not target.is_file():
        return None
    for root in allowed_roots:
        try:
            rr = root.resolve()
            if rr in target.parents or target == rr:
                return target
        except (OSError, ValueError):
            continue
    return None


class SlidingWindowRateLimiter:
    """In-memory per-IP / per-key sliding-window rate limiter (zero Redis required)."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, max_requests: int, window_seconds: int = 60) -> bool:
        now = time.monotonic()
        dq = self._buckets[key]
        cutoff = now - window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= max_requests:
            return False
        dq.append(now)
        return True


rate_limiter = SlidingWindowRateLimiter()
