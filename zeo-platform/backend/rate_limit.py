"""Lightweight in-memory per-IP rate limiter for sensitive endpoints.

Mounted as middleware. Buckets are independent per (ip, endpoint). Designed for
single-instance backends; switch to Redis if you scale out behind a load
balancer.
"""
import time
from collections import deque
from typing import Callable
from fastapi import Request
from fastapi.responses import JSONResponse


# (path_prefix, max_calls, window_seconds) — first match wins
LIMITS = [
    ("/api/auth/login", 10, 60),          # 10 login attempts / minute / IP
    ("/api/auth/register-clinic", 5, 600),  # 5 signups / 10 min / IP
    ("/api/auth/google/session", 20, 60),
    ("/api/auth/patient-registration/request-code", 5, 300),
    ("/api/auth/patient-registration/verify", 10, 300),
    ("/api/auth/forgot-password", 5, 900),
    ("/api/auth/reset-password", 10, 900),
    ("/api/assistant/chat", 30, 60),      # 30 chat msgs / min / IP — caps cost abuse
]
_buckets: dict[tuple[str, str], deque] = {}


def _limit_for(path: str):
    for prefix, max_calls, window in LIMITS:
        if path == prefix or path.startswith(prefix + "/"):
            return prefix, max_calls, window
    return None


async def rate_limit_middleware(request: Request, call_next: Callable):
    cfg = _limit_for(request.url.path)
    if cfg is None:
        return await call_next(request)
    prefix, max_calls, window = cfg
    ip = request.client.host if request.client else "unknown"
    # X-Forwarded-For (single hop trust — fine for K8s ingress)
    xff = request.headers.get("x-forwarded-for")
    if xff:
        ip = xff.split(",")[0].strip()
    key = (ip, prefix)
    now = time.monotonic()
    dq = _buckets.setdefault(key, deque())
    # Drop expired
    while dq and now - dq[0] > window:
        dq.popleft()
    if len(dq) >= max_calls:
        retry_after = int(window - (now - dq[0])) + 1
        return JSONResponse(
            status_code=429,
            content={"detail": f"Too many requests. Retry in {retry_after}s."},
            headers={"Retry-After": str(retry_after)},
        )
    # Successful sign-ins must not consume the shared-IP failure budget. Clinics
    # commonly have every workstation behind one NAT address; counting successes
    # locked out legitimate staff during shift changes and test runs. Other
    # cost-sensitive endpoints continue to count every request.
    if prefix == "/api/auth/login":
        response = await call_next(request)
        if response.status_code >= 400:
            dq.append(now)
        return response
    dq.append(now)
    return await call_next(request)
