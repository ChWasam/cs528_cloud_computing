# CS528 HW4 — Final Report

## GitHub Repository

https://github.com/ChWasam/cs528_cloud_computing/tree/main/cs528-hw4

Code: `service-a/main.py` (web server), `service-b/main.py` (forbidden-country
notifier), `service-a/startup-script.sh` + `service-b/startup-script.sh`
(auto-start on boot), `deploy.sh` (creates everything in one command).

## Architecture

- **Service A** (`cs528-hw4-webserver`, VM, static IP, port 80): Python
  `http.server` serving files from the HW2 bucket on GET/POST. 404 for
  missing files, 501 for unsupported methods, 400 for banned-country
  requests (simulated via an `X-country` header, since VMs have no real
  geolocation).
- **Service B** (`cs528-hw4-forbidden-service`, its own 3rd VM): subscribes
  to Pub/Sub and prints each forbidden request to stdout.
- Both run under their own least-privilege service account and auto-start
  via a `systemd` unit installed by their startup script (survives reboots;
  a plain `nohup` was tried first but doesn't survive the startup script's
  own systemd unit finishing).

## Setup & Run

Everything — service accounts, IAM bindings, Pub/Sub topic/subscription,
static IP, firewall rule, and both VMs — is created by one script:

```bash
cd cs528-hw4
# edit PROJECT_ID (and BUCKET_NAME if different) at the top of deploy.sh
./deploy.sh
```

Requires `gcloud` authenticated with project-admin-level permissions
(service accounts, IAM, Pub/Sub, Compute Engine). The script is idempotent
— safe to re-run.

Key design choices:
- **Single-threaded `HTTPServer`** with a deliberately small
  `request_queue_size = 1` (default is 5) — makes the server's capacity
  limit observable within a handful of concurrent clients (see Stress
  Test below), per the assignment's intent.
- **Cloud Logging** via `google.cloud.logging.Client().setup_logging()` —
  routes normal `logging.warning/error/critical(...)` calls to Cloud
  Logging with structured `json_fields`, since plain `print()`/stdout is
  not auto-captured on a VM (unlike Cloud Functions).

## Verification

**GET → 200** (`/0.html`) and **GET → 404** (nonexistent file), via browser:

![GET 200](SS/step1-browser-get-200.png)
![GET 404](SS/step2-browser-404.png)

**POST → 200** and **PUT → 501**, via browser DevTools Console (address bar
can only do GET):

![POST 200](SS/step6-browser-post-200.png)
![PUT 501](SS/step6-browser-501.png)

**404 → structured WARNING log:**

![404 WARNING](SS/step2-cloud-logging-warning.png)

**501 → structured ERROR log** (same pattern for all 7 unsupported methods
— PUT, DELETE, HEAD, CONNECT, OPTIONS, TRACE, PATCH):

![501 ERROR](SS/step3-cloud-logging-error.png)

**Forbidden country → 400 + structured CRITICAL log + Service B
notification:**

```
$ curl -H "X-country: Cuba" http://<ip>/1.html   →  400 Permission denied

Cloud Logging:
  severity: CRITICAL   jsonPayload: {country: Cuba, filename: 1.html, message: "Forbidden country: Cuba"}

Service B stdout (its own systemd journal, on its own VM):
  Forbidden request from Cuba for file 1.html
```

Confirms the full chain: request → blocked (400) → CRITICAL log on Service A
→ Pub/Sub → Service B (separate VM) prints the notification.

## Stress Test Findings

Web server on the smallest VM (`e2-micro`). Ran 1, 2, 3, then 4 concurrent
instances of the provided `http-client` (no `-v`, 5s timeout per the
professor's guidance) against it, 3 minutes each, sampling the server's
CPU/memory/bandwidth every 2s:

| Concurrent clients | Peak CPU | Peak Memory | Peak Bandwidth | Requests served | Failed (timeout) |
| --- | --- | --- | --- | --- | --- |
| 1 | 17.4% | 440 MB | 16.23 Mbps | 1614 | 0 |
| 2 | 5.4% | 429 MB | 20.78 Mbps | 1963 | 0 |
| 3 | 6.2% | 436 MB | 21.11 Mbps | 1952 | 0 |
| 4 | 5.9% | 438 MB | 21.73 Mbps | 2137 | **13** |

![Performance graph](SS/step8-performance-graph.png)

**It starts failing at 4 concurrent clients** — 0 timeouts at 1–3, 13 at 4.
This is intentional: the server is single-threaded with
`request_queue_size=1`, so only one connection can be queued behind the one
in progress; a 3rd simultaneous connection attempt has its SYN silently
dropped (Linux's default backlog-overflow behavior), which the client sees
as a timeout. With only 1–3 clients the 1-deep queue rarely overflows; at 4
it does.

**Why CPU/memory/bandwidth barely scale with concurrency:** the workload is
I/O-bound (waiting on GCS downloads), not CPU-bound, so extra clients mean
more *queued waiting*, not more server work — CPU stays low (5–17%) and
memory is dominated by fixed interpreter overhead, not per-request growth.
Bandwidth rises slightly from 1→2 clients then plateaus around 20–22 Mbps,
because the server's serial processing + 1-deep queue caps total throughput
regardless of how many clients are waiting — which is exactly why clients
beyond that cap turn into timeouts instead of more throughput.

**Cost:** no new VMs were created for this test (reused the already-running
web server and client). Total network egress across all 4 runs was
≈0.649 GB, under GCP's 1 GB/month free allowance; compute time was a
fraction of a cent even before accounting for the Always Free e2-micro
tier. **Net: ≈$0 spent running the stress test.**

## AI Disclosure

AI (Claude) was used throughout this assignment for: implementation
(both services, startup scripts, `deploy.sh`), debugging real deployment
failures (a GLIBC mismatch on the stress-test client, a missing
`logging.logWriter` IAM role, a `nohup`-vs-`systemd` startup-persistence
bug), designing and running the stress test, and drafting/formatting this
report.
