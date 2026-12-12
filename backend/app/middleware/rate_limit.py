"""In-process rate limiter for the API.

Uses a fixed-window counter keyed by (client IP, route tag). Serverless
deployments on Vercel spin fresh instances so this is a best-effort
defence, not a hard quota — pair it with Supabase Auth's own limits for
signup/signin and with upstream platform limits for abuse control.

Route tags are matched against the request path with ``startswith``; the
longest-matching tag wins. Endpoints that don't match any tag fall back
to the global default.
"""
from __future__ import annotations

import os
import time
from collections import deque
from threading import Lock
from typing import Deque, Dict, Tuple

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

# (max_requests, window_seconds). Tune via env if needed.
_DEFAULT_LIMIT = (int(os.getenv("RATE_LIMIT_DEFAULT_MAX", "120")), int(os.getenv("RATE_LIMIT_DEFAULT_WINDOW", "60")))
_AUTH_LIMIT = (int(os.getenv("RATE_LIMIT_AUTH_MAX", "10")), int(os.getenv("RATE_LIMIT_AUTH_WINDOW", "60")))
_WRITE_LIMIT = (int(os.getenv("RATE_LIMIT_WRITE_MAX", "60")), int(os.getenv("RATE_LIMIT_WRITE_WINDOW", "60")))
_EVAL_LIMIT = (int(os.getenv("RATE_LIMIT_EVAL_MAX", "20")), int(os.getenv("RATE_LIMIT_EVAL_WINDOW", "60")))
# Account reset is destructive and password-gated. 10 attempts per 15 min
# is forgiving enough for a legit user who mis-types their password a few
# times, while still making a brute-force attempt infeasible (~960/day/IP
# worst case — Supabase's own throttles kick in long before that matters).
_RESET_LIMIT = (int(os.getenv("RATE_LIMIT_RESET_MAX", "10")), int(os.getenv("RATE_LIMIT_RESET_WINDOW", "900")))

# Matched against request.url.path. Longer prefix wins.
_ROUTE_LIMITS: Dict[str, Tuple[int, int]] = {
    "/auth": _AUTH_LIMIT,
    "/api/auth": _AUTH_LIMIT,
    "/login": _AUTH_LIMIT,
    "/signup": _AUTH_LIMIT,
    "/send-otp": _AUTH_LIMIT,
    "/verify-otp": _AUTH_LIMIT,
    "/check-email": _AUTH_LIMIT,
    "/resend-verification": _AUTH_LIMIT,
    "/verify-email": _AUTH_LIMIT,
    "/evaluations/static": _EVAL_LIMIT,
    "/evaluations/performance": _EVAL_LIMIT,
    "/api/evaluations/static": _EVAL_LIMIT,
    "/api/evaluations/performance": _EVAL_LIMIT,
    "/quick-save": _WRITE_LIMIT,
    "/api/quick-save": _WRITE_LIMIT,
    "/compare": _WRITE_LIMIT,
    "/api/compare": _WRITE_LIMIT,
    "/playground/chat": _WRITE_LIMIT,
    "/api/playground/chat": _WRITE_LIMIT,
    "/settings/account/reset": _RESET_LIMIT,
    "/api/settings/account/reset": _RESET_LIMIT,
}

_buckets: Dict[Tuple[str, str], Deque[float]] = {}
_lock = Lock()


def _client_key(request: Request) -> str:
    # Trust X-Forwarded-For only if the platform is behind a known proxy. On
    # Vercel the first XFF entry is the real client. Fall back to direct peer.
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    if request.client:
        return request.client.host or "unknown"
    return "unknown"


def _match_limit(path: str) -> Tuple[str, Tuple[int, int]]:
    best = ""
    for prefix in _ROUTE_LIMITS:
        if path.startswith(prefix) and len(prefix) > len(best):
            best = prefix
    if best:
        return best, _ROUTE_LIMITS[best]
    return "__default__", _DEFAULT_LIMIT


def _check(bucket_key: Tuple[str, str], max_req: int, window: int) -> Tuple[bool, int]:
    now = time.monotonic()
    cutoff = now - window
    with _lock:
        q = _buckets.get(bucket_key)
        if q is None:
            q = deque()
            _buckets[bucket_key] = q
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= max_req:
            retry_after = max(1, int(q[0] + window - now))
            return False, retry_after
        q.append(now)
        return True, 0


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        # Never throttle CORS preflights or health checks.
        if request.method == "OPTIONS" or request.url.path in ("/health", "/api/health"):
            return await call_next(request)

        tag, (max_req, window) = _match_limit(request.url.path)
        key = (_client_key(request), tag)
        ok, retry_after = _check(key, max_req, window)
        if not ok:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please slow down and try again."},
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)


def install_rate_limiter(app: FastAPI) -> None:
    if os.getenv("RATE_LIMIT_DISABLED") == "1":
        return
    app.add_middleware(RateLimitMiddleware)
