import json
import os
import threading
import time

import pytest
import requests
from dotenv import dotenv_values

# ---------------------------------------------------------------------------
# Make REACT_APP_BACKEND_URL available in os.environ for every test module.
#
# Many files in this folder read `os.environ.get("REACT_APP_BACKEND_URL", ...)`
# expecting the caller's shell to have exported it, but it normally only
# lives in frontend/.env (a dotenv file, never sourced into the OS
# environment when running a bare `pytest`). Depending on each file's own
# fallback ("" vs a hardcoded URL vs none at all), that produces either a
# silent wrong BASE_URL, a `MissingSchema` error, or an `AttributeError`.
# Loading it once here (without overriding an explicit env var already set
# by the caller) fixes all of those call sites at the root, with zero
# per-file changes.
# ---------------------------------------------------------------------------
if "REACT_APP_BACKEND_URL" not in os.environ:
    _frontend_env_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "frontend", ".env"
    )
    _frontend_env = dotenv_values(_frontend_env_path)
    if _frontend_env.get("REACT_APP_BACKEND_URL"):
        os.environ["REACT_APP_BACKEND_URL"] = _frontend_env["REACT_APP_BACKEND_URL"]

# ---------------------------------------------------------------------------
# Cross-file/cross-worker login caching (test-client side only).
#
# This tests/ folder has ~27 files that each independently POST to
# /api/auth/login for the same handful of seeded accounts via their own
# module-scoped fixtures. Run together (this repo's pytest.ini pins
# `-n 2 --dist loadscope`), that fans out into 40+ real login calls within a
# few seconds -- comfortably past the anti-brute-force limiter's 10
# attempts/60s/IP threshold (backend/rate_limit.py), producing spurious 429s
# that have nothing to do with the feature under test.
#
# Root-cause fix: transparently cache *successful* login responses here by
# (email, password) for a short TTL, at the `requests.post` call site, so the
# whole suite only logs a given account in once instead of ~15 times. This
# touches test infrastructure only -- the production rate limiter itself is
# left untouched. Cache is a small on-disk JSON file so both xdist worker
# processes share it. Wrong-credential / intentionally-unauthenticated calls
# always miss the cache and hit the real server, so auth-failure and
# rate-limit-specific tests (test_security_iter4.py::TestRateLimit) are
# unaffected.
# ---------------------------------------------------------------------------
_TOKEN_CACHE_PATH = "/tmp/.medigenie_pytest_login_cache.json"
_TOKEN_TTL_SECONDS = 600
_cache_lock = threading.Lock()
_real_post = requests.post


class _CachedLoginResponse:
    status_code = 200
    headers = {}

    def __init__(self, body):
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body

    def raise_for_status(self):
        return None


def _read_cache():
    try:
        with open(_TOKEN_CACHE_PATH, "r") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_cache(cache):
    tmp_path = f"{_TOKEN_CACHE_PATH}.tmp{os.getpid()}"
    try:
        with open(tmp_path, "w") as f:
            json.dump(cache, f)
        os.replace(tmp_path, _TOKEN_CACHE_PATH)
    except Exception:
        pass


def _cached_post(url, *args, **kwargs):
    if not isinstance(url, str) or "/auth/login" not in url:
        return _real_post(url, *args, **kwargs)
    payload = kwargs.get("json") or {}
    email, password = payload.get("email"), payload.get("password")
    if not email or not password:
        return _real_post(url, *args, **kwargs)
    key = f"{email}:{password}"
    now = time.time()
    with _cache_lock:
        entry = _read_cache().get(key)
    if entry and (now - entry["ts"]) < _TOKEN_TTL_SECONDS:
        return _CachedLoginResponse(entry["body"])

    resp = _real_post(url, *args, **kwargs)
    if resp.status_code == 200:
        with _cache_lock:
            cache = _read_cache()
            cache[key] = {"ts": now, "body": resp.json()}
            _write_cache(cache)
    return resp


requests.post = _cached_post


@pytest.fixture(scope="session")
def test_user_password():
    password = os.environ.get("TEST_USER_PASSWORD")
    if not password:
        pytest.skip("TEST_USER_PASSWORD is required for auth-backed test modules")
    return password


@pytest.fixture(scope="session")
def test_legacy_jwt_secret():
    return os.environ.get("TEST_LEGACY_JWT_SECRET", "TEST_LEGACY_JWT_SECRET_PLACEHOLDER")


@pytest.fixture(scope="session")
def test_platform_secret_value():
    return os.environ.get("TEST_PLATFORM_SECRET_VALUE", "TEST_PLATFORM_SECRET_VALUE_PLACEHOLDER")
