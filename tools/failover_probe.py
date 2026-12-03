"""Measure what a user sees while a backend is killed.

Sends GET <url>/healthz every --interval seconds, records status, latency and the
X-Served-By header, prints one line per request and writes a CSV. At the end it
prints which backends answered and the longest stretch without a successful answer.

    python tools/failover_probe.py http://<alb-dns> --duration 180 --csv evidence/aws-failover.csv

Standard library only, so it runs anywhere Python 3.10+ is installed.
"""

import argparse
import csv
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime


def probe(url: str, timeout: float) -> tuple[int, str, float]:
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.headers.get("X-Served-By", "?"), time.perf_counter() - start
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("X-Served-By", "-") if e.headers else "-", time.perf_counter() - start
    except Exception as e:  # timeout, connection refused/reset
        return 0, type(e).__name__, time.perf_counter() - start


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("base_url")
    ap.add_argument("--path", default="/healthz")
    ap.add_argument("--interval", type=float, default=0.25)
    ap.add_argument("--timeout", type=float, default=2.0)
    ap.add_argument("--duration", type=float, default=120)
    ap.add_argument("--csv", default="failover.csv")
    args = ap.parse_args()

    url = args.base_url.rstrip("/") + args.path
    rows = []
    end = time.time() + args.duration
    print(f"probing {url} every {args.interval}s for {args.duration}s")
    while time.time() < end:
        ts = time.time()
        status, served_by, latency = probe(url, args.timeout)
        rows.append((ts, status, served_by, round(latency * 1000)))
        mark = "OK " if status == 200 else "ERR"
        clock = datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]
        print(f"{clock} {mark} {status:3} {served_by:42} {rows[-1][3]:5} ms")
        time.sleep(max(0.0, args.interval - (time.time() - ts)))

    with open(args.csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["epoch", "status", "served_by", "latency_ms"])
        w.writerows(rows)

    ok = [r for r in rows if r[1] == 200]
    failed = [r for r in rows if r[1] != 200]
    # Longest time between two consecutive successful answers = what a user would feel.
    gap, gap_from = 0.0, None
    for a, b in zip(ok, ok[1:], strict=False):
        if b[0] - a[0] > gap:
            gap, gap_from = b[0] - a[0], a[0]
    print("\n--- summary ---")
    pct = 100 * len(failed) / max(1, len(rows))
    print(f"requests: {len(rows)}  ok: {len(ok)}  failed: {len(failed)}  ({pct:.1f}%)")
    for backend, n in Counter(r[2] for r in ok).most_common():
        print(f"  {n:5}  {backend}")
    if failed:
        first, last = datetime.fromtimestamp(failed[0][0]), datetime.fromtimestamp(failed[-1][0])
        print(f"failures: {dict(Counter(r[1] for r in failed))}  first at {first:%H:%M:%S}, last at {last:%H:%M:%S}")
    if gap_from:
        since = datetime.fromtimestamp(gap_from)
        print(f"longest gap between successful answers: {gap:.2f}s (from {since:%H:%M:%S.%f})")
    print(f"csv: {args.csv}")


if __name__ == "__main__":
    main()
