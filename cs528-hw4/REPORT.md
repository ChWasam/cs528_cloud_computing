# CS528 HW4 Report

## GitHub Repository

(https://github.com/ChWasam/cs528_cloud_computing/tree/main/cs528-hw4)

## Resource Names Used

| Resource                        | Value |
| -------------------------------- | ----- |
| GCP Project                      | `ece-528-cloud-computing-507521` |
| HW2 Bucket (source files)        | `bu-cs528-your-chwasam-hw2` (blobs under `data/` prefix) |
| Region                           | `us-central1` |
| Web server VM                    | `cs528-hw4-webserver` (`e2-micro`, `us-central1-a`) |
| Web server static IP              | `cs528-hw4-webserver-ip` (`35.208.204.196`, regional, Standard tier) |
| Web server service account       | `cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com` (`roles/storage.objectViewer` on the bucket, `roles/logging.logWriter` on the project, `roles/pubsub.publisher` on the forbidden-requests topic) |
| Firewall rule                    | `cs528-hw4-allow-http` (tcp:80, `0.0.0.0/0`, target tag `hw4-webserver`) |
| Pub/Sub topic                    | `cs528-hw4-forbidden-requests` |
| Pub/Sub subscription              | `cs528-hw4-forbidden-requests-sub` |
| Forbidden-country service VM     | `cs528-hw4-forbidden-service` (`e2-micro`, `us-central1-a`, no static IP) |
| Forbidden-country service account | `cs528-hw4-forbidden-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com` (`roles/pubsub.subscriber` on the subscription only) |
| Client VM                        | `cs528-hw4-client` (`e2-micro`, `us-central1-a`, Ubuntu 24.04 LTS, no service account) |

---

## Step 1: Python Web Server on a VM (GET/POST, static IP, startup script, dedicated service account)

**Code:** `service-a/main.py` — stdlib `http.server.HTTPServer` (single-threaded,
not Flask) on port 80. GET reads the filename from the path; POST reads it
from a JSON or form-encoded body. Serves the blob from
`bu-cs528-your-chwasam-hw2` and returns 200 + contents. `google-cloud-logging`
wired via `setup_logging()` so `logging.*` calls reach Cloud Logging (plain
`print`/stderr is not auto-captured on a VM, unlike Cloud Functions).

**Startup:** `service-a/startup-script.sh`, passed via
`--metadata-from-file=startup-script=...`. Pulls `main.py` and
`requirements.txt` from instance metadata (`main-py`, `requirements-txt`
keys), `pip install`s, then installs/starts a small systemd unit
(`cs528-hw4-fileservice.service`, `Restart=always`) that runs the server.
A plain `nohup ... &` was tried first but doesn't survive: the startup
script runs inside `google-startup-scripts.service`, and systemd kills
everything left in that unit's cgroup once it "finishes" — nohup only
blocks `SIGHUP`, not a cgroup kill. The systemd unit sidesteps that since
it's its own independent unit. Re-runs on every boot since GCE re-executes
the startup script each time (`enable --now` + `restart` is idempotent).

**Setup commands:**

```bash
gcloud iam service-accounts create cs528-hw4-file-service \
  --display-name="CS528 HW4 File Service"

gcloud storage buckets add-iam-policy-binding gs://bu-cs528-your-chwasam-hw2 \
  --member="serviceAccount:cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"

gcloud compute addresses create cs528-hw4-webserver-ip \
  --region=us-central1 \
  --network-tier=Standard

gcloud compute firewall-rules create cs528-hw4-allow-http \
  --direction=INGRESS --action=ALLOW --rules=tcp:80 \
  --source-ranges=0.0.0.0/0 --target-tags=hw4-webserver

gcloud compute instances create cs528-hw4-webserver \
  --zone=us-central1-a \
  --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --address=cs528-hw4-webserver-ip \
  --network-tier=Standard \
  --service-account=cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com \
  --scopes=cloud-platform \
  --tags=hw4-webserver \
  --metadata-from-file=startup-script=service-a/startup-script.sh,main-py=service-a/main.py,requirements-txt=service-a/requirements.txt
```

**Verification:** GET via browser to `http://35.208.204.196/0.html` returns
200 + file contents.

![Step 1 - browser GET 200](SS/step1-browser-get-200.png)

## Step 2: 404 for Non-Existent Files (structured log, severity WARNING)

**Code:** `_serve_file` catches `google.api_core.exceptions.NotFound` around
the blob download, logs `logging.warning(...)` with
`extra={"json_fields": {filename, method, path}}` (so Cloud Logging stores
it as structured `jsonPayload`, not a plain string), and responds 404 +
`Not Found`.

**IAM:** the service account also needed `roles/logging.logWriter` on the
project — without it, `setup_logging()`'s background thread fails to ship
entries (both our app's own logs *and* the GCE guest agent's own
startup-script logging, which surfaced as a `PermissionDenied` error
visible in `journalctl` before this was granted):

```bash
gcloud projects add-iam-policy-binding ece-528-cloud-computing-507521 \
  --member="serviceAccount:cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/logging.logWriter"
```

**Verification:**

```bash
curl -i http://35.208.204.196/does-not-exist.html
```
`HTTP/1.0 404 Not Found` + body `Not Found`.

Browser: `http://35.208.204.196/000000000.html` → "Not Found".

![Step 2 - browser 404](SS/step2-browser-404.png)

**Cloud Logging evidence:**

```bash
gcloud logging read 'resource.type="gce_instance" AND severity=WARNING' --limit=5 --format=json
```

```json
{
  "jsonPayload": {
    "filename": "000000000.html",
    "message": "File not found: 000000000.html",
    "method": "GET",
    "path": "/000000000.html"
  },
  "severity": "WARNING",
  "sourceLocation": {"file": "/opt/cs528-hw4/main.py", "function": "_serve_file", "line": "43"}
}
```

![Step 2 - Cloud Logging WARNING entry](SS/step2-cloud-logging-warning.png)

## Step 3: 501 for Unsupported HTTP Methods (severity ERROR)

**Code:** no new `do_X` handlers needed — `BaseHTTPRequestHandler` already
returns 501 by default for any method without a `do_X` method defined,
which covers all 7 required methods (PUT, DELETE, HEAD, CONNECT, OPTIONS,
TRACE, PATCH). Overrode `log_error` (only reached via that default
`send_error(501, ...)` path — GET/POST/404 never call it) to log
`logging.error(...)` with `extra={"json_fields": {method, path}}`.

**Verification** (status code only, one request per method):

| Method | Status |
| --- | --- |
| GET `/0.html` | 200 |
| POST `/` (JSON body) | 200 |
| GET `/does-not-exist.html` | 404 |
| PUT | 501 |
| DELETE | 501 |
| HEAD | 501 |
| CONNECT | 501 |
| OPTIONS | 501 |
| TRACE | 501 |
| PATCH | 501 |

**Cloud Logging evidence:**

```bash
gcloud logging read 'resource.type="gce_instance" AND severity=ERROR' --limit=10 \
  --format="table(timestamp,jsonPayload.method,jsonPayload.message)"
```

```
TIMESTAMP                    METHOD   MESSAGE
2026-10-13T21:58:30Z         HEAD     Unsupported method: HEAD
2026-10-13T21:58:24Z         PATCH    Unsupported method: PATCH
2026-10-13T21:58:17Z         TRACE    Unsupported method: TRACE
2026-10-13T21:58:05Z         OPTIONS  Unsupported method: OPTIONS
2026-10-13T21:57:56Z         CONNECT  Unsupported method: CONNECT
2026-10-13T21:57:30Z         HEAD     Unsupported method: HEAD
2026-10-13T21:57:24Z         DELETE   Unsupported method: DELETE
2026-10-13T21:57:07Z         PUT      Unsupported method: PUT
```

All 7 methods produced a structured ERROR entry with `method`/`path` fields.

![Step 3 - Cloud Logging ERROR entries](SS/step3-cloud-logging-error.png)

## Step 4: 100 Requests via Provided `http-client` (from a separate VM)

**Client VM:** `cs528-hw4-client`, separate from the web server VM, no
service account (it makes no GCP API calls — only plain HTTP requests to
the web server's static IP, so it needs zero GCP permissions).

**Binary compatibility issue:** the provided `http-client` is a PyInstaller
build requiring `GLIBC_2.38`. The client VM was first created on Debian 12
(glibc 2.36) and the binary failed to run at all. Recreated the VM on
Ubuntu 24.04 LTS (glibc 2.39) instead — no other part of the assignment
requires this VM specifically be Debian, so this was the simplest fix
(vs. patching glibc in place, which risks breaking the whole OS).

**Flags** (from `./http-client --help`): `-s` means "use HTTPS" — since
our server is plain HTTP on port 80, `-s` is *not* passed, and `-p 80` is
passed explicitly.

```bash
gcloud compute instances create cs528-hw4-client \
  --zone=us-central1-a \
  --machine-type=e2-micro \
  --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
  --no-service-account --no-scopes

gcloud compute scp linux_client/http-client cs528-hw4-client:~/http-client --zone=us-central1-a

gcloud compute ssh cs528-hw4-client --zone=us-central1-a --command="
  chmod +x ~/http-client
  ~/http-client -d 35.208.204.196 -b none -w none -i 11999 -p 80 -n 100 -v -t 10 \
    > http-client-100.log 2>&1
  grep -oE '^[0-9]{3} ' http-client-100.log | sort | uniq -c"
```

(`-i 11999` = max file index in the bucket, found via
`gcloud storage ls gs://bu-cs528-your-chwasam-hw2/data/ | sed 's/.*\///; s/\.html$//' | sort -n | tail -1`.)

**Result:** all 100 requests returned `200`. Full verbose log committed at
`evidence/http-client-100.log`.

**Cross-check against the server's own logs** (independent confirmation,
not just the client's view):

```bash
gcloud logging read 'resource.type="gce_instance" AND logName="projects/ece-528-cloud-computing-507521/logs/python" AND textPayload:"<client external IP>"' --freshness=20m
```

Exactly 100 matching entries, one-to-one with the 100 requests.

Note: the server's public static IP also receives occasional unrelated
internet background-scanner traffic (e.g. probes to `/` and `/favicon.ico`
from random IPs) — expected noise for any service on a public IP, not
related to this test.

## Step 5: `curl` Demonstrations (404 and 501)

All 7 unsupported methods and the 404 case were already status-code-verified
in Steps 2/3; here are the full responses (headers + body) for one of each.

**404:**

```bash
curl -i -m 10 http://35.208.204.196/does-not-exist.html
```
```
HTTP/1.0 404 Not Found
Server: BaseHTTP/0.6 Python/3.11.2
Content-Type: text/plain; charset=utf-8
Content-Length: 9

Not Found
```

**501 (PUT):**

```bash
curl -i -m 10 -X PUT http://35.208.204.196/0.html
```
```
HTTP/1.0 501 Unsupported method ('PUT')
Server: BaseHTTP/0.6 Python/3.11.2
Connection: close
Content-Type: text/html;charset=utf-8
Content-Length: 356

<!DOCTYPE HTML>
<html lang="en">
<head><title>Error response</title></head>
<body>
    <h1>Error response</h1>
    <p>Error code: 501</p>
    <p>Message: Unsupported method ('PUT').</p>
    <p>Error code explanation: 501 - Server does not support this operation.</p>
</body>
</html>
```

(The 501 body/title is `BaseHTTPRequestHandler`'s built-in default error
page — not something we wrote — since the assignment only requires the
status code and the ERROR log, not a specific body.)

## Step 6: Browser Demonstrations (screenshot per status case)

A plain address-bar navigation can only issue GET, so POST/PUT were
demonstrated via the browser's own DevTools Console (`fetch()`) — still the
browser, just its built-in JS runtime, same approach as HW3.

**GET → 200** — navigating to `http://35.208.204.196/0.html` renders the
file contents (same screenshot as Step 1).

![GET 200](SS/step1-browser-get-200.png)

**GET → 404** — navigating to a non-existent file renders "Not Found"
(same screenshot as Step 2).

![GET 404](SS/step2-browser-404.png)

**POST → 200** — DevTools Console:
```js
fetch('http://35.208.204.196/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({filename:'0.html'})}).then(r=>r.text().then(t=>console.log(r.status, t.slice(0,80))))
```
Console shows `200` + start of file content.

![POST 200](SS/step6-browser-post-200.png)

**PUT → 501** — DevTools Console:
```js
fetch('http://35.208.204.196/0.html', {method:'PUT'}).then(r=>r.text().then(t=>console.log(r.status, t.slice(0,80))))
```
Console shows `PUT ... 501 (Unsupported method ('PUT'))`.

![PUT 501](SS/step6-browser-501.png)

## Step 7: Forbidden-Country Requests (severity CRITICAL, notify Service 2)

**Design:** VMs have no real geolocation, so (same simulation approach as
HW3) the client sends a custom `X-country` header which Service A checks
against the 9-country embargo list. Chose to **block** the request (400
`Permission denied`) rather than still serve the file, matching the spirit
of "pretend these files are controlled" — logging it without blocking
would leave the material "exported" anyway.

**Communication mechanism:** Google Pub/Sub — Service A publishes
`{country, filename}` to topic `cs528-hw4-forbidden-requests`; Service B
subscribes via `cs528-hw4-forbidden-requests-sub` and prints to stdout.

**Code (`service-a/main.py`):** `_serve_file` checks `X-country` before
touching the bucket; on a match, `logging.critical(...)` (structured,
`json_fields`: country/filename/method/path), publishes to the topic
(`.result()` waits for ack), then responds 400.

**Code (`service-b/main.py`), new:** `pubsub_v1.SubscriberClient()` opens a
streaming pull on the subscription; the callback decodes the JSON payload,
prints `Forbidden request from <country> for file <filename>`, acks.
Run with `python3 -u` (unbuffered) — plain `print()` is block-buffered
when stdout isn't a TTY (as under systemd), so without `-u` nothing
reaches the journal until the buffer fills or the process exits.

**IAM (least privilege):**
- Service A's SA gained `roles/pubsub.publisher` on the topic only.
- Service B got its *own* dedicated SA, `cs528-hw4-forbidden-service`,
  with `roles/pubsub.subscriber` on the subscription — nothing else (no
  storage or logging access needed, since it only prints to stdout).

**Setup commands:**

```bash
gcloud pubsub topics create cs528-hw4-forbidden-requests
gcloud pubsub subscriptions create cs528-hw4-forbidden-requests-sub --topic=cs528-hw4-forbidden-requests

gcloud pubsub topics add-iam-policy-binding cs528-hw4-forbidden-requests \
  --member="serviceAccount:cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/pubsub.publisher"

gcloud iam service-accounts create cs528-hw4-forbidden-service \
  --display-name="CS528 HW4 Forbidden-Country Service"

gcloud pubsub subscriptions add-iam-policy-binding cs528-hw4-forbidden-requests-sub \
  --member="serviceAccount:cs528-hw4-forbidden-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/pubsub.subscriber"

gcloud compute instances create cs528-hw4-forbidden-service \
  --zone=us-central1-a \
  --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --service-account=cs528-hw4-forbidden-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com \
  --scopes=cloud-platform \
  --metadata-from-file=startup-script=service-b/startup-script.sh,main-py=service-b/main.py,requirements-txt=service-b/requirements.txt
```

No static IP and no firewall rule for this VM — nothing connects to it
from outside; it only pulls from Pub/Sub (outbound).

**Verification:**

```bash
curl -s -o /dev/null -w "%{http_code}\n" -m 10 -H "X-country: Cuba" http://35.208.204.196/1.html
```
→ `400`

Cloud Logging (CRITICAL, structured):
```bash
gcloud logging read 'resource.type="gce_instance" AND severity=CRITICAL' --limit=3 \
  --format="table(timestamp,jsonPayload.country,jsonPayload.filename,jsonPayload.message)"
```
```
TIMESTAMP                    COUNTRY  FILENAME  MESSAGE
2026-10-13T23:28:49Z         Iran     0.html    Forbidden country: Iran
```

Service B's own stdout (via its systemd journal, on its own VM):
```bash
gcloud compute ssh cs528-hw4-forbidden-service --zone=us-central1-a \
  --command="sudo journalctl -u cs528-hw4-forbidden-service --no-pager | tail -10"
```
```
python3[1238]: Listening for forbidden-country messages on projects/ece-528-cloud-computing-507521/subscriptions/cs528-hw4-forbidden-requests-sub...
python3[1238]: Forbidden request from Cuba for file 1.html
```

Confirms the full chain: forbidden request → blocked (400) → CRITICAL log
on Service A → Pub/Sub → Service B (separate, auto-started 3rd VM) prints
the notification.

## Step 8: Stress Test (up to 4 concurrent clients, cost, performance graph)

**Smallest VM:** the web server already runs on `e2-micro` since Step 1 —
the smallest general-purpose Compute Engine machine type, so no resizing
was needed.

**Deliberately small `request_queue_size`:** per the professor's hint,
`HTTPServer` derives from `TCPServer` → `BaseServer`, which exposes a
`request_queue_size` class attribute (TCP accept backlog, default 5). Added
a tiny subclass in `main.py` setting it to `1`, so the server actually
starts refusing connections within the ≤4-client budget instead of quietly
queuing everything:
```python
class FileServer(HTTPServer):
    request_queue_size = 1
```

**Client behavior without `-v`:** confirmed via a quick dry run — a
successful request prints nothing to stdout, but a failed/timed-out
request still prints `Timeout received` regardless of `-v` (that flag only
controls dumping successful response bodies). So failures can be counted
from plain stdout without paying the `-v` performance penalty, matching
the "avoid stdio during stress testing" guidance while still getting a
failure signal. Used `-t 5` (5s client timeout) so a request stuck behind
others doesn't wait indefinitely.

**Method:** for each concurrency level (1, 2, 3, 4), ran that many
concurrent `http-client` processes from the existing `cs528-hw4-client` VM
("instance of the client" = a running copy of the program, not a separate
VM) in a loop for a full 3 minutes, while sampling the web server's CPU,
memory, and network bandwidth every 2s (`stress-test/monitor.sh`, reading
`/proc/stat`, `free -m`, `/proc/net/dev`). No new VMs created — reused the
already-running client and web server, keeping cost near zero.

**Results:**

| Concurrent clients | Peak CPU | Peak Memory | Peak Bandwidth | Successful requests (server-side) | Failed (timeout) |
| --- | --- | --- | --- | --- | --- |
| 1 | 17.4% | 440 MB | 16.23 Mbps | 1614 | 0 |
| 2 | 5.4% | 429 MB | 20.78 Mbps | 1963 | 0 |
| 3 | 6.2% | 436 MB | 21.11 Mbps | 1952 | 0 |
| 4 | 5.9% | 438 MB | 21.73 Mbps | 2137 | **13** |

![Step 8 - performance graph](SS/step8-performance-graph.png)

**Answer — it starts failing at 4 concurrent clients.** 0 failures at 1–3,
13 timeouts (summed across the 4 client processes) once a 4th concurrent
client was added. This is a direct, intended consequence of two Step 1/8
design choices: the server is single-threaded (one request handled at a
time) and `request_queue_size=1` means only one connection can be queued
behind it — a 3rd simultaneous connection attempt beyond that gets its SYN
silently dropped (Linux's default `tcp_abort_on_overflow=0` behavior, not
an active refusal), which the client experiences as a timeout. With only
1–3 clients the queue rarely overflows since requests are small/fast; at 4
it starts overflowing often enough to produce visible failures.

**Why CPU/memory/bandwidth don't scale up much with concurrency:** this
workload is I/O-bound, not CPU-bound — each request is mostly the server
waiting on a GCS download, not computing. More concurrent clients mostly
means more *queued waiting*, not more server-side work, so CPU stays low
(5–17%) and roughly flat, and memory is dominated by fixed
Python/interpreter overhead rather than per-request growth. Bandwidth rises
slightly from 1→2 clients (more simultaneous transfers fill the link) then
plateaus around 20–22 Mbps — the server's serial processing + 1-deep queue
caps total throughput regardless of how many clients are waiting, which is
exactly why extra clients beyond that cap turn into timeouts instead of
more throughput.

**Cost:**
- No new VMs were created for this test — it reused the already-running
  `cs528-hw4-webserver` and `cs528-hw4-client` (both `e2-micro`), so it
  added no new VM-hours beyond what was already running for the rest of
  the assignment.
- Network egress (the cost component that actually scales with this test,
  since traffic went server → client over the public IP): summed from the
  monitor logs, totaled **≈0.649 GB** across all 4 runs. GCP's Always Free
  tier includes 1 GB/month of outbound data to North America — this test
  used under two-thirds of that, so it fell entirely within the free
  allowance. (If it had been billed at the standard ~$0.12/GB rate, that
  would be ≈$0.078 — shown for transparency, not because it was charged.)
- Compute: even attributing the full ~12.4 minutes of elevated activity
  (4 × ~3.1 min) to 2 `e2-micro` VMs at the on-demand rate (~$0.0084/hr)
  comes to a fraction of a cent (~$0.004) — and one of the project's three
  `e2-micro` VMs already qualifies for the Always Free tier's 1
  instance/month in `us-central1` regardless.
- **Net: ≈$0 actual billed cost for this test.**

## Step 9: Single Script to Create All VMs and Auto-Start Both Services

**Script:** `deploy.sh` (repo root of `cs528-hw4/`). Consolidates every
`gcloud` command from Steps 1 and 7 — service accounts, IAM bindings,
Pub/Sub topic/subscription, static IP, firewall rule, and both VMs — into
one script. Auto-start on boot is already built into each service's own
`startup-script.sh` (passed via `--metadata-from-file`), so creating the
VM is sufficient to get both programs running with no manual step after.

Each command is wrapped in a small `run()` helper that swallows an
"already exists" failure (`|| echo skipped`) so the script is safe to
re-run (e.g. if it's interrupted partway, or to recreate just the VMs
after deleting them) without erroring out on resources that already exist
from a prior run.

**How to invoke it:**

1. Set the project ID (and bucket name, if different) at the top of
   `deploy.sh`:
   ```bash
   PROJECT_ID="your-project-id"
   BUCKET_NAME="your-hw2-bucket-name"
   ```
2. Make sure `gcloud` is authenticated and has permission to create
   service accounts, IAM bindings, Pub/Sub resources, and Compute Engine
   resources in that project (i.e. your account needs at least
   `roles/owner` or an equivalent combination of `roles/iam.serviceAccountAdmin`,
   `roles/resourcemanager.projectIamAdmin`, `roles/pubsub.admin`,
   `roles/compute.admin`).
3. Run it from inside `cs528-hw4/` (it also `cd`s to its own directory
   internally, so the relative `service-a/`/`service-b/` metadata file
   paths resolve regardless of where you invoke it from):
   ```bash
   cd cs528-hw4
   ./deploy.sh
   ```

That single command creates:
- `cs528-hw4-file-service` and `cs528-hw4-forbidden-service` service
  accounts, each granted only the roles its VM actually needs (least
  privilege — `storage.objectViewer` + `logging.logWriter` +
  `pubsub.publisher` for the web server; `pubsub.subscriber` only for the
  forbidden-country service).
- The `cs528-hw4-forbidden-requests` Pub/Sub topic + subscription.
- A static external IPv4 address (`cs528-hw4-webserver-ip`, regional,
  Standard tier) and the `tcp:80` firewall rule.
- `cs528-hw4-webserver` — boots, pulls `service-a/main.py` from its
  instance metadata, and starts serving on port 80.
- `cs528-hw4-forbidden-service` — boots, pulls `service-b/main.py` from
  its instance metadata, and starts listening on Pub/Sub.

---

## AI Disclosure

*(to fill in at the end, listing specific parts where AI assistance was used)*
