# CS528 HW3 Report

## GitHub Repository

(https://github.com/ChWasam/cs528_cloud_computing/tree/main/cs528-hw3)

## Resource Names Used

| Resource                           | Value                                                                           |
| ---------------------------------- | ------------------------------------------------------------------------------- |
| GCP Project                        | `ece-528-cloud-computing-507521`                                                |
| HW2 Bucket (source files)          | `bu-cs528-your-chwasam-hw2` (blobs under `data/` prefix)                        |
| Service A service account          | `cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com` |
| Pub/Sub topic (forbidden requests) | `cs528-hw3-forbidden-requests`                                                  |
| Pub/Sub subscription               | `cs528-hw3-forbidden-requests-sub`                                              |
| Forbidden-request log object       | `forbidden/forbidden_requests.log`                                              |
| Region                             | `us-central1`                                                                   |

---

## Step 1: HTTP GET/POST File-Serving Cloud Function

**Goal:** A Cloud Function that accepts GET and POST requests, serves file contents from the HW2 bucket with a 200-OK status, and runs under a dedicated service account (not the default compute SA).

### Setup commands

```bash
gcloud config set project ece-528-cloud-computing-507521

gcloud iam service-accounts create cs528-hw3-file-service

gcloud storage buckets add-iam-policy-binding gs://bu-cs528-your-chwasam-hw2 \
  --member="serviceAccount:cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"

gcloud pubsub topics create cs528-hw3-forbidden-requests

gcloud pubsub topics add-iam-policy-binding cs528-hw3-forbidden-requests \
  --member="serviceAccount:cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/pubsub.publisher"

gcloud functions deploy hw3-file-service \
  --gen2 \
  --runtime=python312 \
  --region=us-central1 \
  --source=. \
  --entry-point=serve_file \
  --service-account=cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com \
  --trigger-http \
  --allow-unauthenticated
```

### Why a dedicated service account?

By default, a Cloud Function runs as the project's default compute service
account, which typically holds broad `Editor`-level access across the whole
project — far more than this function needs. Instead, `cs528-hw3-file-service`
was created specifically for this workload and granted only two narrow
roles: `roles/storage.objectViewer` on the HW2 bucket (read-only, scoped to
that one bucket) and `roles/pubsub.publisher` on the forbidden-requests topic
(needed for Step 7). This follows the principle of least privilege — if the
function's code were ever compromised, the blast radius is limited to
reading that one bucket and publishing to that one topic, not full project
access. It's also the same identity Service B (Step 8) impersonates, so both
halves of the system share one well-scoped, auditable identity rather than
each reaching for broader default credentials.

### Code

`service-a/main.py`, `service-a/requirements.txt` (see GitHub link above).

Note: missing-file and non-GET/POST handling are intentionally minimal here
(unsupported methods return 501 as a placeholder; missing files are not yet
caught and will error) — proper 404/501 behavior is implemented in Steps 2–3.

### Verification (GET / POST return 200 + file contents)

Deployed URL: `https://hw3-file-service-z2cslqa5vq-uc.a.run.app`
(equivalently `https://us-central1-ece-528-cloud-computing-507521.cloudfunctions.net/hw3-file-service`)

**GET**

```bash
curl -is https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 200
content-type: text/html; charset=utf-8
content-length: 97586
...
<!DOCTYPE html>
<html>
<body>
Lorem ipsum dolor sit amet, ...
```

**POST**

```bash
curl -is -X POST https://hw3-file-service-z2cslqa5vq-uc.a.run.app \
  -H "Content-Type: application/json" \
  -d '{"filename": "0.html"}'
```

```
HTTP/2 200
content-type: text/html; charset=utf-8
content-length: 97586
...
<!DOCTYPE html>
<html>
<body>
Lorem ipsum dolor sit amet, ...
```

**Browser** (also serves Step 6's GET screenshot): navigating to
`https://hw3-file-service-z2cslqa5vq-uc.a.run.app/4242.html` renders the file contents, `200`.

![GET 200](step-6/GET-200.png){ width=75% }

---

## Step 2: 404 for Non-Existent Files

**Approach:** attempt `blob.download_as_text()` directly and catch
`google.api_core.exceptions.NotFound`, rather than calling `blob.exists()`
first — one API round-trip instead of two, and avoids a
check-then-use race condition. On a miss, two things are logged per the
assignment's requirement for both structured logs and plain print statements:

- Structured: `print(json.dumps({"severity": "WARNING", "message": "File not found", "filename": ..., "method": ..., "path": ...}))`
  — Cloud Functions captures stdout automatically, and Cloud Logging parses
  JSON with a `severity`/`message` field into a proper structured entry with
  no extra library or IAM role needed (per the course's Python logging doc).
- Simple: `print(f"404: {filename} not found")`.

Then returns `("Not Found", 404)`.

### Verification

```bash
curl -is https://hw3-file-service-z2cslqa5vq-uc.a.run.app/does-not-exist.html
```

```
HTTP/2 404
content-type: text/html; charset=utf-8
...
Not Found
```

Browser: `https://hw3-file-service-z2cslqa5vq-uc.a.run.app/000000000.html` -> renders "Not Found" (Step 6 evidence).

![GET 404](step-6/GET-404.png){ width=75% }

### Cloud Logging evidence

```bash
gcloud functions logs read hw3-file-service --region=us-central1 --limit=20
```

```
         hw3-file-service  GTn3P4wcZLyA  2026-10-06 23:19:33.092  404: not-exist.html not found
WARNING  hw3-file-service  GTn3P4wcZLyA  2026-10-06 23:19:33.091  File not found
         hw3-file-service  GTn3P4wcZLyA  2026-10-06 23:19:32.997  Requested file: not-exist.html
```

Both the structured `WARNING`-level entry ("File not found", with
filename/method/path fields) and the plain print line ("404: ... not found")
appear for the same request, confirming both logging forms work.
TODO: attach Logs Explorer screenshot for the final PDF.

## Step 3: 501 for Unsupported HTTP Methods

**Approach:** the `else` branch of the method check (anything not GET/POST)
logs a structured entry (`severity`, `message`, `method`, `path`) and a plain
print line, then returns `("Unsupported method", 501)` — same dual-logging
pattern as the 404 case in Step 2.

### Verification

Tested all seven methods listed in the assignment (PUT, DELETE, HEAD,
CONNECT, OPTIONS, TRACE, PATCH), capturing full headers and body for each:

**PUT**

```bash
curl -is -X PUT https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: 3585cea4a887eedd0e11d677fd6740ff;o=1
date: Tue, 06 Oct 2026 23:41:01 GMT
server: Google Frontend
content-length: 18
alt-svc: h3=":443"; ma=2592000,h3-29=":443"; ma=2592000

Unsupported method
```

**DELETE**

```bash
curl -is -X DELETE https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: a85f144a03de8273509412bf01ff013b
date: Tue, 06 Oct 2026 23:41:01 GMT
server: Google Frontend
content-length: 18
alt-svc: h3=":443"; ma=2592000,h3-29=":443"; ma=2592000

Unsupported method
```

**HEAD**

```bash
curl -is -X HEAD https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: c606fd646a62b4213fa4d52160aa8495
content-length: 18
date: Tue, 06 Oct 2026 23:41:02 GMT
server: Google Frontend
alt-svc: h3=":443"; ma=2592000,h3-29=":443"; ma=2592000
```

(HEAD responses never include a body per HTTP spec, even though
`content-length: 18` confirms the same `Unsupported method` body was computed.)

**OPTIONS**

```bash
curl -is -X OPTIONS https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: 4ea2edadbd0a6b4c9a0593c56df170b4
date: Tue, 06 Oct 2026 23:41:02 GMT
server: Google Frontend
content-length: 18
alt-svc: h3=":443"; ma=2592000,h3-29=":443"; ma=2592000

Unsupported method
```

**TRACE**

```bash
curl -is -X TRACE https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 405
content-type: text/html; charset=UTF-8
referrer-policy: no-referrer
content-length: 1596
alt-svc: h3=":443"; ma=2592000,h3-29=":443"; ma=2592000

<!DOCTYPE html>
<html lang=en>
  <title>Error 405 (Method Not Allowed)!!1</title>
  ...
  <p><b>405.</b> <ins>That's an error.</ins>
  <p>The request method <code>TRACE</code> is inappropriate for the URL <code>/0.html</code>.  <ins>That's all we know.</ins>
```

**PATCH**

```bash
curl -is -X PATCH https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: be7dbe0cbcff18b3be48a08198dd93de
date: Tue, 06 Oct 2026 23:41:02 GMT
server: Google Frontend
content-length: 18
alt-svc: h3=":443"; ma=2592000,h3-29=":443"; ma=2592000

Unsupported method
```

**CONNECT**

```bash
curl -is -X CONNECT https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 400
content-length: 54
content-type: text/html; charset=UTF-8
date: Tue, 06 Oct 2026 23:41:02 GMT

<html><title>Error 400 (Bad Request)!!1</title></html>
```

**Finding — TRACE and CONNECT never reach the function at all.** The five
methods that hit our code (PUT, DELETE, HEAD, OPTIONS, PATCH) all return
`content-length: 18` with body `Unsupported method` and a
`server: Google Frontend` / `x-cloud-trace-context` header pair — i.e. a real
response from our Flask handler. TRACE instead returns Google's own branded
"Error 405" HTML page (Google logo, robot image, no `x-cloud-trace-context`,
no `server: Google Frontend`), and CONNECT returns a bare generic
"Error 400" page with no app-identifying headers either. Both are rejected by
Google's HTTP/2 frontend in front of Cloud Run before the request is ever
forwarded to the application — standard infrastructure-level behavior (TRACE
is commonly blocked to prevent cross-site tracing attacks; CONNECT is only
meaningful for proxy tunneling and isn't a valid verb for a plain HTTPS
endpoint).

### Cloud Logging evidence

Immediately after the 7-method test above:

```bash
gcloud functions logs read hw3-file-service --region=us-central1 --limit=15
```

Real output:

```
LEVEL    NAME              EXECUTION_ID  TIME_UTC                 LOG
         hw3-file-service  OCJAH0IrWp7c  2026-10-06 23:41:02.426  501: PATCH not implemented
WARNING  hw3-file-service  OCJAH0IrWp7c  2026-10-06 23:41:02.426  Unsupported method
E        hw3-file-service                2026-10-06 23:41:02.422
         hw3-file-service  HQc5GheMrpyr  2026-10-06 23:41:02.146  501: OPTIONS not implemented
WARNING  hw3-file-service  HQc5GheMrpyr  2026-10-06 23:41:02.146  Unsupported method
E        hw3-file-service                2026-10-06 23:41:02.135
         hw3-file-service  tLgU3rIM0NLd  2026-10-06 23:41:02.028  501: HEAD not implemented
WARNING  hw3-file-service  tLgU3rIM0NLd  2026-10-06 23:41:02.028  Unsupported method
E        hw3-file-service                2026-10-06 23:41:02.025
         hw3-file-service  JdE6Lqqd5soh  2026-10-06 23:41:01.906  501: DELETE not implemented
WARNING  hw3-file-service  JdE6Lqqd5soh  2026-10-06 23:41:01.906  Unsupported method
E        hw3-file-service                2026-10-06 23:41:01.903
         hw3-file-service  luopOdRWNguP  2026-10-06 23:41:01.802  501: PUT not implemented
WARNING  hw3-file-service  luopOdRWNguP  2026-10-06 23:41:01.802  Unsupported method
E        hw3-file-service                2026-10-06 23:41:01.793
```

Exactly 5 execution entries appear (PUT, DELETE, HEAD, OPTIONS, PATCH), each
with both the structured `WARNING` entry and the plain print line, in the
23:41:01–23:41:02 window — with no entry at all for TRACE or CONNECT, which
were sent chronologically between OPTIONS and PATCH. This confirms, from the
function's own logs (not just the HTTP response), that TRACE/CONNECT never
executed any of our code.
TODO: attach Logs Explorer screenshot for the final PDF.

## Step 4: 100 Requests via Provided `http-client`

**Discovering usage:**

```bash
./http-client --help
```

```
usage: http-client [-h] [-d DOMAIN] [-b BUCKET] [-w WEBDIR] [-n NUM_REQUESTS] [-i INDEX] [-p PORT] [-f] [-s] [-v] [-r RANDOM] [-t TIMEOUT]
```

**Finding the max file index** in the bucket (needed for `-i`):

```bash
gcloud storage ls gs://bu-cs528-your-chwasam-hw2/data/ | sed 's/.*\///; s/\.html$//' | sort -n | tail -1
```

Result: `11999`.

**Validating the flags with a single request first**, since the help text
alone didn't make clear how `-b`/`-w` affect the constructed path:

```bash
./http-client -d hw3-file-service-z2cslqa5vq-uc.a.run.app -b none -w none -i 11999 -n 1 -s -v
```

```
Requesting  /6352.html  from  hw3-file-service-z2cslqa5vq-uc.a.run.app 443
200 OK
content-type: text/html; charset=utf-8
...
```

This confirmed `-b none -w none` makes it request `/<index>.html` directly,
matching how `serve_file` parses the path. (As a sanity check, omitting
`-b`/`-w` entirely was also tried — it defaults to inserting a `webdir/`
segment, producing `/webdir/6766.html`, which 404s against this app for the
wrong reason. Confirms `-b none -w none` is required here.)

### Running 100 requests

```bash
mkdir -p evidence
./http-client -d hw3-file-service-z2cslqa5vq-uc.a.run.app -b none -w none -i 11999 -n 100 -s -v > evidence/http-client-100.log 2>&1
grep -oE "^[0-9]{3} " evidence/http-client-100.log | sort | uniq -c
wc -l evidence/http-client-100.log
```

Real output:

```
 100 200
1100 evidence/http-client-100.log
```

All 100 requests returned `200 OK`. Full verbose log (request URL + headers +
body for every one of the 100 requests) committed at
`cs528-hw3/evidence/http-client-100.log`.

### Cross-checking against Cloud Logging

```bash
gcloud functions logs read hw3-file-service --region=us-central1 --limit=600 | grep "2026-10-07 00:25" | grep -c "Served file:"
```

```
100
```

Exactly 100 `"Served file: ..."` entries appear in the function's own logs
within the 00:25:07–00:25:28 UTC window, matching the 100-request run
one-to-one — independent confirmation (from inside the app, not just the
client's view) that all 100 requests were actually handled successfully.

## Step 5: `curl` Demonstrations (GET, POST, 404, 501)

All four cases were already demonstrated with `curl` and real output while
building Steps 1–3; summarized together here as the assignment asks for.

**GET -> 200**

```bash
curl -is https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 200
content-type: text/html; charset=utf-8
content-length: 97586
...
<!DOCTYPE html>
<html>
<body>
Lorem ipsum dolor sit amet, ...
```

**POST -> 200**

```bash
curl -is -X POST https://hw3-file-service-z2cslqa5vq-uc.a.run.app \
  -H "Content-Type: application/json" \
  -d '{"filename": "0.html"}'
```

```
HTTP/2 200
content-type: text/html; charset=utf-8
content-length: 97586
...
<!DOCTYPE html>
<html>
<body>
Lorem ipsum dolor sit amet, ...
```

**404 -> non-existent file**

```bash
curl -is https://hw3-file-service-z2cslqa5vq-uc.a.run.app/does-not-exist.html
```

```
HTTP/2 404
content-type: text/html; charset=utf-8
x-cloud-trace-context: ec9a9437a60e126b05bebbe0d994e3dc;o=1
date: Tue, 06 Oct 2026 23:19:08 GMT
server: Google Frontend
...
Not Found
```

**501 -> every unsupported method tested**

```bash
curl -is -X PUT https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: 3585cea4a887eedd0e11d677fd6740ff;o=1
content-length: 18

Unsupported method
```

```bash
curl -is -X DELETE https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: a85f144a03de8273509412bf01ff013b
content-length: 18

Unsupported method
```

```bash
curl -is -X HEAD https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: c606fd646a62b4213fa4d52160aa8495
content-length: 18
```

(HEAD responses never include a body per HTTP spec; `content-length: 18`
confirms the same `Unsupported method` body was computed.)

```bash
curl -is -X OPTIONS https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: 4ea2edadbd0a6b4c9a0593c56df170b4
content-length: 18

Unsupported method
```

```bash
curl -is -X PATCH https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 501
content-type: text/html; charset=utf-8
x-cloud-trace-context: be7dbe0cbcff18b3be48a08198dd93de
content-length: 18

Unsupported method
```

TRACE and CONNECT were also tested per the assignment's method list, but
return `405`/`400` respectively from Google's HTTP/2 frontend before ever
reaching the application — see Step 3 for the full real output and the
log-based proof that they never execute any of our code.

Full detail (including the Cloud Logging cross-check for both the 404 and
501 cases) is in Steps 2 and 3. Full GET/POST evidence is in Step 1.

## Step 6: Browser Demonstrations (screenshot per status case)

**GET -> 200** — navigating directly to `/4242.html` renders the file contents.

![GET 200](step-6/GET-200.png){ width=75% }

**GET -> 404** — navigating to a non-existent file (`/000000000.html`) renders "Not Found".

![GET 404](step-6/GET-404.png){ width=75% }

**POST -> 200** — plain address-bar navigation can't send POST, so the
browser's own DevTools Console was used (still the browser, just its built-in
JS runtime) to run a `fetch()` POST with the filename in the JSON body;
console shows `200` and the returned file contents.

![POST 200](step-6/POST-200.png){ width=75% }

**PUT -> 501** — same approach, `fetch()` with `method: "PUT"`; console shows
`501 (Not Implemented)` and body `"Unsupported method"`.

![PUT 501](step-6/PUT-501.png){ width=75% }

## Step 7: X-country Header / Forbidden Countries -> 400 + Pub/Sub Notify

### Setup commands

```bash
gcloud pubsub subscriptions create cs528-hw3-forbidden-requests-sub --topic=cs528-hw3-forbidden-requests
```

```
Created subscription [projects/ece-528-cloud-computing-507521/subscriptions/cs528-hw3-forbidden-requests-sub].
```

This subscription exists now so the publish step below can be verified end
to end; the permanent consumer (Service B) is built in Step 8 against this
same subscription.

### Approach

`main.py` now reads the `X-country` header after the method check (so
unsupported methods still get `501` first) and compares it against the set
of embargoed countries (North Korea, Iran, Cuba, Myanmar, Iraq, Libya,
Sudan, Zimbabwe, Syria). On a match, it publishes a JSON message
(`country`, `filename`, `method`, `path`) to the `cs528-hw3-forbidden-requests`
Pub/Sub topic — `.result()` is called on the publish so the function waits
for confirmation the message was actually accepted before responding — logs
it (structured + plain print, same pattern as the 404/501 cases), and
returns `("Permission denied", 400)`. `requirements.txt` gained
`google-cloud-pubsub`; no new IAM grant was needed since the service account
already had `roles/pubsub.publisher` on this topic from Step 1's setup.

### Verification

**400 for a forbidden country:**

```bash
curl -is -H "X-country: Iran" https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 400
content-type: text/html; charset=utf-8
x-cloud-trace-context: 71e2e992229b3000c3e67cacace879ae;o=1
date: Wed, 07 Oct 2026 01:26:55 GMT
server: Google Frontend
content-length: 17
alt-svc: h3=":443"; ma=2592000,h3-29=":443"; ma=2592000

Permission denied
```

**Confirming the message actually reached Pub/Sub** (pulled from the
subscription created above):

```bash
gcloud pubsub subscriptions pull cs528-hw3-forbidden-requests-sub --auto-ack --limit=5
```

```
┌─────────────────────────────────────────────────────────────────────────────┬────────────────────┬──────────────┬────────────┬───────────────────┬────────────┐
│                                      DATA                                    │     MESSAGE_ID     │ ORDERING_KEY │ ATTRIBUTES │ DELIVERY_ATTEMPT  │ ACK_STATUS │
├─────────────────────────────────────────────────────────────────────────────┼────────────────────┼──────────────┼────────────┼───────────────────┼────────────┤
│ {"country": "Iran", "filename": "0.html", "method": "GET", "path": "/0.html"}│ 22295826730592847   │              │            │                   │ SUCCESS    │
└─────────────────────────────────────────────────────────────────────────────┴────────────────────┴──────────────┴────────────┴───────────────────┴────────────┘
```

The pulled message content exactly matches what `main.py` publishes,
confirming the publish path works end to end (acknowledged successfully).

**Sanity check — a non-forbidden country still works normally:**

```bash
curl -is -H "X-country: Canada" https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

```
HTTP/2 200
content-type: text/html; charset=utf-8
x-cloud-trace-context: 04e867f42538180e116fbad32b6fa6dd;o=1
date: Wed, 07 Oct 2026 01:34:37 GMT
server: Google Frontend
```

Confirms the country check only blocks the embargoed list and doesn't
interfere with normal requests.

## Step 8: Local Service B (Impersonation, No Keys, No Bare ADC Login)

### Auth mechanism chosen

Three options were considered for authenticating Service B as the same
service account as Service A:

1. **Downloaded service account key file.** Rejected — a long-lived static
   secret on the laptop's disk that never expires on its own and can be
   copied/leaked with no built-in revocation trigger.
2. **Bare `gcloud auth application-default login`.** Rejected — explicitly
   banned by the assignment. It writes _your own_ personal OAuth credential
   to disk with broad, standing access, not scoped to this one task.
3. **Impersonation via `gcloud auth application-default login --impersonate-service-account=<SA>`.** Chosen.

**How it works:** you authenticate once as yourself (your personal Google
login), but the ADC file written to disk doesn't contain your credentials —
it's a pointer telling the client libraries to call the IAM Credentials API
and mint a short-lived access token _for the service account_ on each use.
This requires your user to first be granted `roles/iam.serviceAccountTokenCreator`
on that service account. The resulting token is scoped only to that one
least-privilege SA's permissions, is automatically time-limited (expires
~1 hour after issue and must be re-minted — it simply stops working after
that window rather than lingering indefinitely like a key file), and every
mint is recorded in Cloud Audit Logs as "you, impersonating the SA."

**Why this one:** it meets the assignment's own constraints exactly — no
key file to manage or leak, and no use of the banned bare ADC-login command
— while still letting Service B transparently pick up credentials through
the standard `google.auth.default()` path with zero extra code, since the
Storage and Pub/Sub client libraries already check this ADC file
automatically.

### Setup commands

```bash
gcloud auth application-default login --impersonate-service-account=cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com
```

Granting the author's own account permission to impersonate the SA (required
for the command above to succeed), and the extra bucket/subscription
permissions Service B needs beyond what Service A already had:

```bash
# allow the author's user to mint tokens for this service account
gcloud iam service-accounts add-iam-policy-binding \
  cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com \
  --member="user:ch.wasam@gmail.com" \
  --role="roles/iam.serviceAccountTokenCreator"

# write access to the bucket, to create/overwrite the forbidden-requests log
gcloud storage buckets add-iam-policy-binding gs://bu-cs528-your-chwasam-hw2 \
  --member="serviceAccount:cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/storage.objectAdmin"

# pull access on the subscription
gcloud pubsub subscriptions add-iam-policy-binding cs528-hw3-forbidden-requests-sub \
  --member="serviceAccount:cs528-hw3-file-service@ece-528-cloud-computing-507521.iam.gserviceaccount.com" \
  --role="roles/pubsub.subscriber"
```

(`roles/storage.objectAdmin` was used rather than `objectCreator` because
overwriting an existing object to append a new line requires
`storage.objects.delete` in addition to `create`, which `objectCreator`
alone does not grant.)

### Code

`service-b/main.py` (`requirements.txt`: `google-cloud-pubsub`,
`google-cloud-storage`). A `pubsub_v1.SubscriberClient()` opens a streaming
pull on `cs528-hw3-forbidden-requests-sub`; for every message received, the
callback decodes the JSON payload, prints
`Forbidden request from <country> for file <filename>` to stdout, appends
that same line to `forbidden/forbidden_requests.log` in the bucket
(read-modify-write via `download_as_text()` / `upload_from_string()`,
guarded by a `threading.Lock` since the client delivers messages on
background threads), then acknowledges the message. Both the Storage and
Pub/Sub clients pick up the impersonated identity automatically via
`google.auth.default()` — no credentials code is written.

### Running it

```bash
cd service-b
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

### Verification

With Service B running locally and listening, forbidden-country requests
were sent to Service A from a separate terminal:

```bash
curl -is -H "X-country: Cuba" https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
curl -is -H "X-country: Libya" https://hw3-file-service-z2cslqa5vq-uc.a.run.app/0.html
```

Both returned `400 Permission denied`, as in Step 7:

![Terminal 2 - curl commands](step8/terminal2-serviceb-curlcommands.png){ width=75% }

Service B's own terminal printed each forbidden request to stdout in
real time as the messages arrived over Pub/Sub:

![Terminal 1 - Service B stdout](step8/terminal1-serviceb-main.png){ width=75% }

The bucket now contains `forbidden/forbidden_requests.log`, confirming
Service B successfully wrote to a separate directory in the bucket using
its impersonated identity:

![Bucket - forbidden directory](step8/bucket.png){ width=75% }

![Bucket - forbidden_requests.log contents](step8/bucketfor-bidden_requests.log.png){ width=75% }

---

## AI Disclosure

AI assistance (Claude) was used for the following, specific parts of this assignment:

1. **Debugging the `gcloud auth application-default login` impersonation setup (Step 8).** Setting up Service B's credentials hit a real, multi-step failure: assuming Project Owner implicitly included `iam.serviceAccounts.getAccessToken` (it does not), then a second failure where `Storage Object Creator` turned out to be insufficient to overwrite an existing log object (missing `storage.objects.delete`). AI helped diagnose both permission errors from the actual error messages/tracebacks and identify the correct IAM roles (`roles/iam.serviceAccountTokenCreator`, `roles/storage.objectAdmin`) needed to fix them.

2. **Testing the 501 (unsupported method) case from a browser (Step 6).** Since a browser's address bar can only issue GET requests, AI suggested using the DevTools Console's `fetch()` API to send POST/PUT requests directly from the browser to demonstrate the 200 (POST) and 501 (PUT) cases.

3. **Converting this Markdown report to PDF.** AI was used to assist with the Markdown-to-PDF conversion process for final submission.

4. Ai used is setting up this complete report
