"""Authentication, request-ownership and rate limiting for SmartBasket AI.

Keeps three concerns in one place:
  * admin auth for endpoints that mutate marketplace data (vendors, prices, scraper)
  * per-browser ownership of chat sessions, so one visitor cannot read another's chats
  * coarse in-memory rate limiting, so the paid Gemini path cannot be drained
"""

import os
import re
import secrets
import threading
import time
from collections import deque

from fastapi import Header, HTTPException, Request


MAX_MESSAGE_CHARS = 2000
OWNER_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")

# window_seconds, max_requests
CHAT_RATE_LIMIT = (60, 15)
WRITE_RATE_LIMIT = (60, 60)

_buckets: dict[str, deque] = {}
_buckets_lock = threading.Lock()


def admin_key_configured() -> bool:
    return bool(os.getenv("ADMIN_API_KEY", "").strip())


def require_admin(x_admin_key: str | None = Header(default=None)) -> str:
    """Gate marketplace writes behind a shared admin key.

    Fails closed: if ADMIN_API_KEY is not set the endpoint is unusable rather
    than open to everyone.
    """
    expected = os.getenv("ADMIN_API_KEY", "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Admin API is disabled because ADMIN_API_KEY is not configured on the server.",
        )
    if not x_admin_key or not secrets.compare_digest(x_admin_key.strip(), expected):
        raise HTTPException(status_code=401, detail="Invalid or missing admin API key.")
    return x_admin_key


def require_owner_token(x_owner_token: str | None = Header(default=None)) -> str:
    """Identify the calling browser so chat sessions can be scoped to it."""
    token = (x_owner_token or "").strip()
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Missing X-Owner-Token header. Reload the app to get a new session token.",
        )
    if not OWNER_TOKEN_RE.match(token):
        raise HTTPException(status_code=422, detail="Malformed owner token.")
    return token


def new_owner_token() -> str:
    return secrets.token_urlsafe(24)


def _client_key(request: Request, token: str | None) -> str:
    if token:
        return f"t:{token}"
    client = request.client
    return f"ip:{client.host if client else 'unknown'}"


def enforce_rate_limit(request: Request, token: str | None, limit: tuple[int, int]) -> None:
    window_seconds, max_requests = limit
    key = f"{limit[0]}:{limit[1]}:{_client_key(request, token)}"
    now = time.monotonic()
    with _buckets_lock:
        bucket = _buckets.setdefault(key, deque())
        while bucket and now - bucket[0] > window_seconds:
            bucket.popleft()
        if len(bucket) >= max_requests:
            retry_after = max(1, int(window_seconds - (now - bucket[0])))
            raise HTTPException(
                status_code=429,
                detail=f"Too many requests. Try again in {retry_after}s.",
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now)
        # Opportunistically drop idle buckets so this dict cannot grow without bound.
        if len(_buckets) > 4096:
            for stale_key in [k for k, v in _buckets.items() if not v or now - v[-1] > 3600]:
                _buckets.pop(stale_key, None)
