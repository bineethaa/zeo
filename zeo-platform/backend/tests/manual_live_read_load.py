"""Bounded, read-only production load probe for MediGenie.

Credentials are accepted only through environment variables. The probe logs in
once, then exercises GET endpoints at a capped aggregate request rate.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import statistics
import threading
import time
import urllib.error
import urllib.request


PUBLIC_PATHS = (
    "/api/health",
    "/api/public/clinics",
    "/api/public/directory/doctors",
    "/api/plans/public",
)
ADMIN_PATHS = (
    "/api/admin/dashboard-v2",
    "/api/admin/clinics",
    "/api/admin/plans",
    "/api/admin/webhooks/events",
)


def request(url: str, token: str | None = None, payload: dict | None = None) -> tuple[int, float]:
    headers = {"Accept": "application/json", "User-Agent": "MediGenie-QA-Load/1.0"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=15) as response:
            response.read()
            return response.status, (time.perf_counter() - started) * 1000
    except urllib.error.HTTPError as error:
        error.read()
        return error.code, (time.perf_counter() - started) * 1000
    except Exception:
        return 0, (time.perf_counter() - started) * 1000


def percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[min(len(ordered) - 1, math.ceil(len(ordered) * quantile) - 1)]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="https://api.medigenie.in")
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--rps", type=float, default=5.0)
    args = parser.parse_args()
    if not (1 <= args.concurrency <= 25 and 1 <= args.duration <= 300 and 0.5 <= args.rps <= 25):
        raise SystemExit("Safety bounds: concurrency 1-25, duration 1-300s, RPS 0.5-25")

    email = os.environ.get("MEDIGENIE_LOAD_EMAIL")
    password = os.environ.get("MEDIGENIE_LOAD_PASSWORD")
    token = None
    if email and password:
        req = urllib.request.Request(
            f"{args.base_url}/api/auth/login",
            data=json.dumps({"email": email, "password": password}).encode(),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                token = json.loads(response.read())["token"]
        except urllib.error.HTTPError as error:
            raise SystemExit(f"Login failed with HTTP {error.code}") from error

    paths = PUBLIC_PATHS + (ADMIN_PATHS if token else ())
    deadline = time.monotonic() + args.duration
    lock = threading.Lock()
    results: list[tuple[str, int, float]] = []

    def worker(worker_id: int) -> None:
        index = worker_id
        interval = args.concurrency / args.rps
        while time.monotonic() < deadline:
            path = paths[index % len(paths)]
            status, latency = request(f"{args.base_url}{path}", token if path in ADMIN_PATHS else None)
            with lock:
                results.append((path, status, latency))
            index += args.concurrency
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(interval, remaining))

    started = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        list(executor.map(worker, range(args.concurrency)))
    elapsed = time.monotonic() - started
    latencies = [item[2] for item in results]
    failures = [item for item in results if item[1] < 200 or item[1] >= 400]
    statuses: dict[str, int] = {}
    paths_summary: dict[str, dict[str, int]] = {}
    for path, status, _ in results:
        statuses[str(status)] = statuses.get(str(status), 0) + 1
        path_statuses = paths_summary.setdefault(path, {})
        path_statuses[str(status)] = path_statuses.get(str(status), 0) + 1
    summary = {
        "concurrency": args.concurrency,
        "target_rps": args.rps,
        "duration_seconds": round(elapsed, 2),
        "requests": len(results),
        "achieved_rps": round(len(results) / elapsed, 2),
        "failures": len(failures),
        "statuses": statuses,
        "paths": paths_summary,
        "latency_ms": {
            "mean": round(statistics.fmean(latencies), 2) if latencies else 0,
            "p50": round(percentile(latencies, 0.50), 2),
            "p95": round(percentile(latencies, 0.95), 2),
            "p99": round(percentile(latencies, 0.99), 2),
            "max": round(max(latencies), 2) if latencies else 0,
        },
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
