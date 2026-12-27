"""Download from the SEC at six requests a second or less. Files are kept and asked for once, unless a caller wants them fresh."""

from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import gzip
import os
from pathlib import Path
import sys
import threading
import time
import urllib.error
import urllib.request

from engine.config import ASSET_FRAMES, CACHE_DIR, DATA_DIR, FLOAT_FRAMES


class RateLimiter:
    def __init__(self, min_interval: float = 1.0 / 6.0) -> None:
        self._interval = min_interval
        self._lock = threading.Lock()
        self._next_ts = 0.0
        self._consecutive_403 = 0

    def wait(self) -> None:
        with self._lock:
            if self._consecutive_403 >= 3:
                raise RuntimeError("Halting: 3 consecutive HTTP 403 responses from SEC")
            now = time.monotonic()
            if now < self._next_ts:
                time.sleep(self._next_ts - now)
            self._next_ts = time.monotonic() + self._interval

    def record_status(self, code: int) -> None:
        with self._lock:
            if code == 403:
                self._consecutive_403 += 1
            else:
                self._consecutive_403 = 0


def user_agent() -> str:
    contact = os.environ.get("SEC_CONTACT", "").strip()
    if not contact:
        sys.exit("SEC_CONTACT environment variable is required for SEC requests.")
    return f"recast-research {contact}"


def fetch_one(
    url: str,
    dest: Path,
    limiter: RateLimiter,
    ua: str,
    fresh: bool = False,
) -> tuple[str, str]:
    if not fresh and dest.exists() and dest.stat().st_size > 0:
        return url, "CACHED"
    dest.parent.mkdir(parents=True, exist_ok=True)
    backoffs = (5, 10, 20)
    attempt = 0
    while True:
        limiter.wait()
        req = urllib.request.Request(
            url,
            headers={"User-Agent": ua, "Accept-Encoding": "gzip"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
                if resp.info().get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                limiter.record_status(resp.status)
                tmp = dest.with_suffix(dest.suffix + ".tmp")
                tmp.write_bytes(raw)
                os.replace(tmp, dest)
                return url, "FETCHED"
        except urllib.error.HTTPError as exc:
            limiter.record_status(exc.code)
            if exc.code == 404:
                return url, "404"
            if exc.code in (403, 429) or exc.code >= 500:
                if attempt < len(backoffs):
                    time.sleep(backoffs[attempt])
                    attempt += 1
                    continue
            raise
        except (urllib.error.URLError, TimeoutError):
            if attempt < len(backoffs):
                time.sleep(backoffs[attempt])
                attempt += 1
                continue
            raise


def fetch_batch(
    jobs: list[tuple[str, Path]],
    workers: int = 4,
    fresh: bool = False,
) -> list[tuple[str, str]]:
    if not jobs:
        return []
    pending = [(u, p) for u, p in jobs if fresh or not (p.exists() and p.stat().st_size > 0)]
    if not pending:
        return [(u, "CACHED") for u, _ in jobs]
    ua = user_agent()
    limiter = RateLimiter(1.0 / 6.0)
    misses: list[tuple[str, str]] = []
    results: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {
            pool.submit(fetch_one, url, path, limiter, ua, fresh): (url, path)
            for url, path in pending
        }
        for fut in as_completed(futs):
            url, status = fut.result()
            results.append((url, status))
            if status == "404":
                misses.append((url, status))
    if misses:
        miss_path = DATA_DIR / "fetch_misses.csv"
        write_hdr = not miss_path.exists()
        with miss_path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            if write_hdr:
                writer.writerow(["url", "status"])
            writer.writerows(misses)
    return results


def frame_jobs() -> list[tuple[str, Path]]:
    jobs: list[tuple[str, Path]] = []
    for frame in FLOAT_FRAMES:
        url = f"https://data.sec.gov/api/xbrl/frames/dei/EntityPublicFloat/USD/{frame}.json"
        jobs.append((url, CACHE_DIR / "frames" / f"float_{frame}.json"))
    for frame in ASSET_FRAMES:
        url = f"https://data.sec.gov/api/xbrl/frames/us-gaap/Assets/USD/{frame}.json"
        jobs.append((url, CACHE_DIR / "frames" / f"assets_{frame}.json"))
    return jobs
