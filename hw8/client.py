import argparse
import random
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone


def send_request(host, port, max_index, timeout):
    filename = f"{random.randint(0, max_index)}.html"
    url = f"http://{host}:{port}/{filename}"
    start = time.perf_counter()
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            elapsed_ms = (time.perf_counter() - start) * 1000
            zone = resp.headers.get("X-Zone", "unknown")
            return filename, resp.status, zone, elapsed_ms, None
    except urllib.error.HTTPError as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000
        zone = exc.headers.get("X-Zone", "unknown") if exc.headers else "unknown"
        return filename, exc.code, zone, elapsed_ms, None
    except Exception as exc:  # connection refused, timeout, etc.
        elapsed_ms = (time.perf_counter() - start) * 1000
        return filename, None, None, elapsed_ms, str(exc)


def main():
    parser = argparse.ArgumentParser(
        description="Sends one GET request per second to the load balancer "
        "(same request shape as the HW3/HW4 http-client: a random file by "
        "index), printing the X-Zone response header on each reply."
    )
    parser.add_argument("--host", required=True, help="Load balancer IP or hostname")
    parser.add_argument("--port", type=int, default=80)
    parser.add_argument("--max-index", type=int, default=11999, help="Highest file index in the bucket")
    parser.add_argument("--interval", type=float, default=1.0, help="Seconds between requests")
    parser.add_argument("--count", type=int, default=0, help="Stop after N requests (0 = run until Ctrl+C)")
    parser.add_argument("--timeout", type=float, default=5.0, help="Per-request timeout in seconds")
    args = parser.parse_args()

    zone_counts = Counter()
    error_count = 0
    total = 0

    try:
        while args.count == 0 or total < args.count:
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            filename, status, zone, elapsed_ms, error = send_request(
                args.host, args.port, args.max_index, args.timeout
            )
            total += 1
            if error:
                error_count += 1
                print(f"{now} GET /{filename} -> ERROR: {error} ({elapsed_ms:.0f}ms)")
            else:
                zone_counts[zone] += 1
                print(f"{now} GET /{filename} -> {status} zone={zone} ({elapsed_ms:.0f}ms)")
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass

    print("\n--- Summary ---")
    print(f"Total requests: {total}")
    print(f"Errors: {error_count}")
    for zone, count in zone_counts.most_common():
        pct = 100 * count / total if total else 0
        print(f"  {zone}: {count} ({pct:.1f}%)")


if __name__ == "__main__":
    main()
