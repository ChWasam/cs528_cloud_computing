# Chaudhry Wasam Ur Rehman

# CS528 HW4 — Final Report


## GitHub Repository

https://github.com/ChWasam/cs528_cloud_computing/tree/main/cs528-hw4

Code: `service-a/main.py` (web server), `service-b/main.py` (forbidden-country
notifier), `service-a/startup-script.sh` + `service-b/startup-script.sh`.

## Resource Names

| Resource | Value |
| --- | --- |
| Project | `ece-528-cloud-computing-507521` |
| Bucket | `bu-cs528-your-chwasam-hw2` (`data/` prefix) |
| Region / Zone | `us-central1` / `us-central1-a` |
| Web server VM / static IP | `cs528-hw4-webserver` / `35.208.204.196` |
| Forbidden-country service VM | `cs528-hw4-forbidden-service` (no static IP) |
| Client VM (testing only) | `cs528-hw4-client` |
| Pub/Sub topic / subscription | `cs528-hw4-forbidden-requests` / `-sub` |

**Redeploy pattern** (used whenever `main.py` changes in later steps):
```bash
gcloud compute instances add-metadata <vm> --zone=us-central1-a \
  --metadata-from-file=main-py=<service>/main.py
gcloud compute instances reset <vm> --zone=us-central1-a
```

---

## Step 1 — Web server on a VM (GET/POST, static IP, startup script, dedicated SA)

`service-a/main.py`: stdlib `http.server.HTTPServer` on port 80. GET reads
the filename from the request path; POST reads it from a JSON/form body.
Returns 200 + file contents from the bucket.

```bash
gcloud iam service-accounts create cs528-hw4-file-service \
  --display-name="CS528 HW4 File Service"

gcloud storage buckets add-iam-policy-binding gs://bu-cs528-your-chwasam-hw2 \
  --member="serviceAccount:cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"

gcloud compute addresses create cs528-hw4-webserver-ip \
  --region=us-central1 --network-tier=Standard

gcloud compute firewall-rules create cs528-hw4-allow-http \
  --direction=INGRESS --action=ALLOW --rules=tcp:80 \
  --source-ranges=0.0.0.0/0 --target-tags=hw4-webserver

gcloud compute instances create cs528-hw4-webserver \
  --zone=us-central1-a --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --address=cs528-hw4-webserver-ip --network-tier=Standard \
  --service-account=cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com \
  --scopes=cloud-platform --tags=hw4-webserver \
  --metadata-from-file=startup-script=service-a/startup-script.sh,main-py=service-a/main.py,requirements-txt=service-a/requirements.txt
```

Service account is scoped to the minimum needed: `storage.objectViewer` on
just this bucket, nothing project-wide.

**Auto-start:** `startup-script.sh` pulls `main.py`/`requirements.txt` from
instance metadata, `pip install`s, and installs/starts a `systemd` unit
(`Restart=always`). A plain `nohup ... &` was tried first but doesn't
survive — the startup script runs inside `google-startup-scripts.service`,
and systemd kills everything left in that unit's cgroup once it finishes;
`nohup` only blocks `SIGHUP`, not a cgroup kill. `systemd` re-runs on every
boot (`enable --now` + `restart` is idempotent), satisfying "start
automatically upon VM creation."

**Verified:** `curl http://35.208.204.196/0.html` → `200` + file contents
(browser confirmation in Step 6).

## Step 2 — 404 for non-existent files, structured WARNING log

`_serve_file` catches `NotFound` around the bucket download and logs
`logging.warning(...)` with `extra={"json_fields": {...}}` (structured
`jsonPayload`, not plain text), then responds 404.

```bash
gcloud projects add-iam-policy-binding ece-528-cloud-computing-507521 \
  --member="serviceAccount:cs528-hw4-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/logging.logWriter"
```
(Needed for `setup_logging()`'s background thread to ship entries at all —
plain `print()`/stdout is not auto-captured on a VM, unlike Cloud
Functions.)

```bash
curl -i http://35.208.204.196/does-not-exist.html
# HTTP/1.0 404 Not Found

gcloud logging read 'resource.type="gce_instance" AND severity=WARNING' --limit=5 --format=json
```

**Cloud Logging contents:**

![404 WARNING](SS/step2-cloud-logging-warning.png)

## Step 3 — 501 for unsupported methods, structured ERROR log

No new `do_X` handlers needed — `BaseHTTPRequestHandler` already returns
501 by default for any method without one, covering all 7 required (PUT,
DELETE, HEAD, CONNECT, OPTIONS, TRACE, PATCH). Overrode `log_error`
(only reached via that default path) to log `logging.error(...)` with
structured `method`/`path` fields.

```bash
curl -i -X PUT http://35.208.204.196/0.html
# HTTP/1.0 501 Unsupported method ('PUT')

gcloud logging read 'resource.type="gce_instance" AND severity=ERROR' --limit=10 \
  --format="table(timestamp,jsonPayload.method,jsonPayload.message)"
```

**Cloud Logging contents:**

![501 ERROR](SS/step3-cloud-logging-error.png)

**All status codes verified together**, one request per case:
```bash
curl -s -o /dev/null -w "GET 0.html: %{http_code}\n" http://35.208.204.196/0.html
curl -s -o /dev/null -w "POST 0.html: %{http_code}\n" -X POST http://35.208.204.196/ -H "Content-Type: application/json" -d '{"filename":"0.html"}'
curl -s -o /dev/null -w "GET missing: %{http_code}\n" http://35.208.204.196/does-not-exist.html
curl -s -o /dev/null -w "PUT: %{http_code}\n" -X PUT http://35.208.204.196/0.html
curl -s -o /dev/null -w "DELETE: %{http_code}\n" -X DELETE http://35.208.204.196/0.html
curl -s -o /dev/null -w "HEAD: %{http_code}\n" -I http://35.208.204.196/0.html
curl -s -o /dev/null -w "CONNECT: %{http_code}\n" -X CONNECT http://35.208.204.196/0.html
curl -s -o /dev/null -w "OPTIONS: %{http_code}\n" -X OPTIONS http://35.208.204.196/0.html
curl -s -o /dev/null -w "TRACE: %{http_code}\n" -X TRACE http://35.208.204.196/0.html
curl -s -o /dev/null -w "PATCH: %{http_code}\n" -X PATCH http://35.208.204.196/0.html
```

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

Cross-checked against the server's own Cloud Logging entries (ERROR count
for the 7 methods, WARNING for the missing file) — all matched one-to-one.

## Step 4 — 100 requests via provided `http-client`, from a separate VM

```bash
gcloud compute instances create cs528-hw4-client \
  --zone=us-central1-a --machine-type=e2-micro \
  --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
  --no-service-account --no-scopes

gcloud compute scp linux_client/http-client cs528-hw4-client:~/http-client --zone=us-central1-a

# max file index in the bucket
gcloud storage ls gs://bu-cs528-your-chwasam-hw2/data/ | sed 's/.*\///; s/\.html$//' | sort -n | tail -1
# -> 11999

gcloud compute ssh cs528-hw4-client --zone=us-central1-a --command="
  chmod +x ~/http-client
  ~/http-client -d 35.208.204.196 -b none -w none -i 11999 -p 80 -n 100 -v -t 10 > http-client-100.log 2>&1
  grep -oE '^[0-9]{3} ' http-client-100.log | sort | uniq -c"
```

(The client VM needs no service account — it only makes plain HTTP
requests, no GCP API calls. `-s` in `http-client` means "use HTTPS"; since
our server is plain HTTP, it's omitted and `-p 80` is passed instead. The
provided `http-client` binary is a PyInstaller build requiring
`GLIBC_2.38`; Debian 12's glibc (2.36) was too old, so the client VM uses
Ubuntu 24.04 LTS instead.)

**Result:** all 100 requests returned `200`. Cross-checked against the
server's own logs (independent confirmation):
```bash
gcloud logging read 'resource.type="gce_instance" AND logName="projects/ece-528-cloud-computing-507521/logs/python" AND textPayload:"<client ip>"' --freshness=20m
```
→ exactly 100 matching entries.

## Step 5 — `curl` demonstrations (404 and 501)

```bash
curl -i -m 10 http://35.208.204.196/does-not-exist.html
```
```
HTTP/1.0 404 Not Found
Content-Length: 9

Not Found
```

```bash
curl -i -m 10 -X PUT http://35.208.204.196/0.html
```
```
HTTP/1.0 501 Unsupported method ('PUT')
Content-Length: 356
```

## Step 6 — Browser demonstration (one request per status case)

Address bar only does GET; POST/PUT demonstrated via the browser's own
DevTools Console (`fetch()`).

**GET → 200**, **GET → 404**:

![GET 200](SS/step1-browser-get-200.png)
![GET 404](SS/step2-browser-404.png)

**POST → 200** (`fetch('http://35.208.204.196/', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({filename:'0.html'})})`)
and **PUT → 501** (`fetch('http://35.208.204.196/0.html', {method:'PUT'})`):

![POST 200](SS/step6-browser-post-200.png)
![PUT 501](SS/step6-browser-501.png)

## Step 7 — Forbidden-country requests (CRITICAL log, notify Service B)

VMs have no real geolocation, so an `X-country` header simulates it;
Service A checks it against the 9-country list and **blocks** the request
(400) rather than still serving the file.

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
  --zone=us-central1-a --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --service-account=cs528-hw4-forbidden-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com \
  --scopes=cloud-platform \
  --metadata-from-file=startup-script=service-b/startup-script.sh,main-py=service-b/main.py,requirements-txt=service-b/requirements.txt
```

`service-b/main.py`: subscribes via `pubsub_v1.SubscriberClient()`, prints
`Forbidden request from <country> for file <filename>` on each message, and
acks. Run with `python3 -u` (unbuffered) — plain `print()` is block-buffered
under `systemd` (not a TTY), so without `-u` nothing reaches the journal
until the process exits. No static IP/firewall rule needed — this VM only
makes outbound Pub/Sub calls.

Service A's SA got `pubsub.publisher` on the topic only; Service B's own
dedicated SA got `pubsub.subscriber` on the subscription only — no
storage/logging access, since it only prints to stdout.

**Verification:**
```bash
curl -H "X-country: Cuba" http://35.208.204.196/1.html
# -> 400 Permission denied

gcloud logging read 'resource.type="gce_instance" AND severity=CRITICAL' --limit=3 \
  --format="table(timestamp,jsonPayload.country,jsonPayload.filename,jsonPayload.message)"
# -> CRITICAL   Iran   0.html   Forbidden country: Iran

gcloud compute ssh cs528-hw4-forbidden-service --zone=us-central1-a \
  --command="sudo journalctl -u cs528-hw4-forbidden-service --no-pager | tail -10"
# -> Forbidden request from Cuba for file 1.html
```

Confirms the full chain: request → blocked (400) → CRITICAL log on
Service A → Pub/Sub → Service B (its own 3rd VM) prints the notification.

## Step 8 — Stress test

Web server already on the smallest VM (`e2-micro`, since Step 1).

**Made the server actually fail within 4 clients:** `HTTPServer` derives
from `TCPServer` → `BaseServer`, which exposes `request_queue_size` (TCP
accept backlog, default 5). Set it to `1`:
```python
class FileServer(HTTPServer):
    request_queue_size = 1
```
then redeployed (see redeploy pattern above).

**Client flags:** no `-v` (per the professor's guidance — it's slow because
printing to a terminal is expensive) and a short `-t 5` timeout, so a
request stuck behind others fails fast instead of waiting forever. Without
`-v`, a successful request prints nothing but a failed one still prints
`Timeout received` — enough to count failures without the `-v` overhead.

**Method:** for each concurrency level (1, 2, 3, 4), ran that many
concurrent `http-client` instances from the client VM for 3 minutes
(`stress-test/client_load.sh`), while sampling the server's CPU/memory/
bandwidth every 2s (`stress-test/monitor.sh`, reading `/proc/stat`,
`free -m`, `/proc/net/dev`):
```bash
# on the web server VM
~/monitor.sh run<N>.csv 185
# on the client VM, concurrently
~/client_load.sh <N> run<N>
```
No new VMs created — reused the already-running client and server.

**Results:**

| Concurrent clients | Peak CPU | Peak Memory | Peak Bandwidth | Requests served | Failed (timeout) |
| --- | --- | --- | --- | --- | --- |
| 1 | 17.4% | 440 MB | 16.23 Mbps | 1614 | 0 |
| 2 | 5.4% | 429 MB | 20.78 Mbps | 1963 | 0 |
| 3 | 6.2% | 436 MB | 21.11 Mbps | 1952 | 0 |
| 4 | 5.9% | 438 MB | 21.73 Mbps | 2137 | **13** |

![Performance graph](SS/step8-performance-graph.png)

**It starts failing at 4 concurrent clients** (0 timeouts at 1–3, 13 at 4).
With `request_queue_size=1`, only one connection can be queued behind the
one being served; a 3rd simultaneous connection attempt has its SYN
silently dropped (Linux's default backlog-overflow behavior), which the
client experiences as a timeout. At 1–3 clients the 1-deep queue rarely
overflows; at 4 it does.

**How CPU/memory/bandwidth scale, and why:** the workload is I/O-bound
(waiting on GCS downloads), not CPU-bound, so more concurrent clients
mostly means more *queued waiting*, not more server work — CPU stays low
(5–17%) and roughly flat, and memory is dominated by fixed interpreter
overhead rather than per-request growth. Bandwidth rises slightly from
1→2 clients then plateaus around 20–22 Mbps, because the server's serial
processing + 1-deep queue caps total throughput regardless of how many
clients are waiting — exactly why clients beyond that cap turn into
timeouts instead of more throughput.

**Cost:** no new VMs created for this test. Total network egress across
all 4 runs ≈0.649 GB — under GCP's 1 GB/month free allowance to North
America. Compute time (~12.4 min total across 2 `e2-micro` VMs) comes to a
fraction of a cent even before the Always Free e2-micro tier.
**Net: ≈$0 spent running the stress test.**

## Step 9 — Single script to create both VMs and auto-start both services

`deploy.sh` (repo root of `cs528-hw4/`) consolidates every command above
(service accounts, IAM bindings, Pub/Sub, static IP, firewall rule, and
both VM creates) into one idempotent script.

**Invoke it:**
```bash
cd cs528-hw4
# edit PROJECT_ID (and BUCKET_NAME if different) at the top of deploy.sh
./deploy.sh
```
Requires `gcloud` authenticated with permission to create service accounts,
IAM bindings, Pub/Sub resources, and Compute Engine resources in that
project. Both services start automatically on boot via their own
`startup-script.sh` — no manual step after the VMs are created.

## AI Disclosure
1. Used to learn like how start the web server automatically upon VM creation
2. During stress test take help in the procedure to understand it 
3. Used ai in creating the graph for stress test 
4. In creating deploy.sh
5. Used to make this report and converting it to pdf at the end 
