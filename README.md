# CS528 Cloud Computing

Coursework for CS528 (Cloud Computing), MS Data Science. Nine assignments, all built
on Google Cloud Platform, each one adding a layer on top of the last.

The thread running through the whole semester is a single web service that serves HTML
files out of a Cloud Storage bucket. It starts as a plain Python script, becomes a
Cloud Function, then a VM, then a VM with a database behind it, then two VMs behind a
load balancer, then a container on Kubernetes, and finally the whole thing rebuilt as
Terraform code. Along the way there are side quests into data processing, machine
learning, and database normalization using the traffic the service generated.

**Repo:** https://github.com/ChWasam/cs528_cloud_computing
**GCP project:** `ece-528-cloud-computing-507521`
**Shared data bucket:** `gs://bu-cs528-your-chwasam-hw2` (12,000 generated HTML pages
used by almost every assignment after HW2)

## Assignments

| # | Folder | Topic |
| --- | --- | --- |
| 2 | `cs528-hw2/` | Cloud Storage, PageRank and closeness centrality from scratch |
| 3 | `cs528-hw3/` | Cloud Functions, Pub/Sub, IAM and service account impersonation |
| 4 | `cs528-hw4/` | Compute Engine web server, structured logging, stress testing |
| 5 | `hw5/` | Cloud SQL, request logging at scale, timing instrumentation |
| 6 | `hw6/` | 3rd normal form migration, two scikit-learn models |
| 7 | `hw7/` | Apache Beam and Cloud Dataflow pipelines |
| 8 | `hw8/` | Network load balancer, health checks, failover timing |
| 9 | `hw9/` | Docker, Artifact Registry, GKE Autopilot, Workload Identity |
| 10 | `hw10/` | Terraform, rebuilding the whole stack as infrastructure as code |

Each folder has its own `REPORT.md` (and a PDF version) with the exact commands,
outputs, and screenshots that were submitted.

---

### HW2: Cloud Storage and graph algorithms

A 12,000 page "miniweb" of HTML files that link to each other, uploaded to a world
readable GCS bucket, read by a single threaded Python program that builds a directed
graph and computes link statistics, PageRank, and closeness centrality with no graph
libraries allowed.

The same program ran in three places (local laptop, Cloud Shell, and an `e2-medium`
Compute Engine VM), producing identical results in all three. The local machine was
actually the fastest at ~32 minutes, which was the interesting part: raw CPU strength
beat network proximity to the bucket, because the shared vCPUs in Cloud Shell and on
the small VM were slower at the CPU bound centrality phase than a dedicated core.

**Topics:** bucket creation, storage classes, uniform bucket level access, making a
bucket public with an `allUsers` IAM binding, least privilege service accounts instead
of running as owner, and the distinction between `roles/storage.objectViewer` (covers
`storage.objects.get/list`) and `storage.buckets.get` (not covered by that role, which
breaks `client.get_bucket()` but not `client.bucket()`). On the algorithm side: the
PageRank iteration with damping and a convergence threshold, closeness centrality via
per node BFS, adjacency list versus adjacency matrix tradeoffs at 12,000 nodes and 1.9M
edges, and list-indexed-by-id lookups outperforming dict lookups in the hot loops.

### HW3: Cloud Functions, Pub/Sub and impersonation

The file reader rebuilt as a Gen2 Cloud Function serving files over HTTP, with proper
status code handling: 200 for a hit, 404 for a missing file, 501 for any method that is
not GET or POST. An `X-country` header check against a list of nine embargoed countries
returns 400 and publishes a message to Pub/Sub when one shows up. A second local
service subscribes to that topic, prints each forbidden request, and appends it to a
log file in the bucket.

**Topics:** deploying HTTP triggered Cloud Functions under a dedicated service account
instead of the default compute account (which carries project wide Editor by default),
Pub/Sub topics, subscriptions, publisher/subscriber IAM roles, and calling `.result()`
on a publish so the function confirms delivery before responding. Structured logging by
printing JSON with a `severity` field, which Cloud Logging parses automatically.

The authentication section covers three ways a local process can act as a service
account: a downloaded key file (a long lived secret on disk), a bare
`gcloud auth application-default login` (writes a broad personal credential), and
impersonation via `--impersonate-service-account` (writes a pointer so client libraries
mint a short lived, audited, self-expiring token for the scoped service account
instead). Also covers why `roles/storage.objectCreator` is not enough to overwrite an
existing object (appending a line is delete plus create, which needs `objectAdmin`).

### HW4: Compute Engine, logging and stress testing

The same service rebuilt as a plain `http.server` on an `e2-micro` VM with a static IP,
a firewall rule, and a startup script, plus a second VM running the Pub/Sub listener and
a third running the load client. Stress tested with 1 to 4 concurrent clients for three
minutes each while sampling CPU, memory, and bandwidth every two seconds.

**Topics:** making a service start automatically on boot. A `nohup ... &` inside the
startup script does not survive, because the startup script runs inside
`google-startup-scripts.service` and systemd kills everything left in that unit's
cgroup once it finishes (`nohup` only blocks SIGHUP, not a cgroup kill). The fix is a
real systemd unit with `Restart=always`, which also restarts the service on every boot.

Also covers: passing code to a VM through instance metadata and redeploying with
`add-metadata` plus `reset`; VMs not auto-capturing stdout the way Cloud Functions do,
so `roles/logging.logWriter` plus the Cloud Logging library with
`extra={"json_fields": {...}}` are needed for structured entries; `print()` being block
buffered under systemd (not a TTY), so `python3 -u` is required or nothing reaches the
journal until the process exits; and `BaseHTTPRequestHandler` already returning 501 for
any method without a handler, covering all seven unsupported methods for free.

For the stress test, the server did not fail within four clients at the default TCP
accept backlog, so `request_queue_size` was lowered to 1. It then failed at exactly
four clients with 13 timeouts. The results show the workload is I/O bound waiting on
GCS, not CPU bound: extra clients produce queued waiting rather than more throughput,
CPU stays flat at 5 to 17%, and bandwidth plateaus near 21 Mbps regardless of client
count.

### HW5: Cloud SQL and request logging

A MySQL 8.4 Cloud SQL instance behind the web server, logging every request to a
`requests` table (country, client IP, gender, age, income, banned flag, timestamp,
requested file) and every non-200 response to a separate `request_errors` table. A load
test of 100,000 requests from two client VMs, with each stage of request handling
instrumented using `time.perf_counter()`, and statistics computed over the resulting
dataset.

**Topics:** Cloud SQL provisioning, the `cloudsql.client` role, connecting through the
Cloud SQL Python Connector with SQLAlchemy and PyMySQL instead of hardcoding an IP,
passing DB credentials through VM metadata read into environment variables rather than
committing them, and opening one connection at process start and reusing it instead of
reconnecting per request.

The timing breakdown is the main result: reading a file from Cloud Storage averaged
119 ms per request and accounted for 3.17 of the run's total hours, while the database
insert averaged 7.3 ms and header extraction averaged 0.067 ms. Network I/O to object
storage dominates everything else by two orders of magnitude, which matches the
performance pattern seen in HW2 and HW4.

Also includes a Cloud Function on an hourly Cloud Scheduler trigger that stops the
Cloud SQL instance if it is running (so a forgotten database does not quietly run up
cost), deployed as authenticated rather than public since it can shut down a database.

Final numbers from 106,847 rows: 101,771 successful versus 5,076 unsuccessful, 4,956
requests from banned countries, a near perfect male/female split, and top countries,
age group, and income group computed with SQL aggregates.

### HW6: Database normalization and machine learning

The HW5 schema normalized to third normal form, followed by two scikit-learn models
trained on the resulting data from a VM.

**Topics:** identifying a transitive dependency with data, not guesswork. The
`requests` table had `id -> client_ip -> country -> is_banned`, confirmed against the
real data (zero IPs mapped to more than one country). That gets split into a
`countries` table and an `ip_country` table rather than one combined table, since a
combined `ip_country(client_ip, country, is_banned)` would still carry the same
transitive dependency internally. The `request_errors` table looks normalizable but
is not, since the same filename can legitimately produce either a 400 or a 404. The
migration itself is `CREATE TABLE` plus `INSERT ... SELECT DISTINCT` plus
`ALTER TABLE ... DROP COLUMN, ADD FOREIGN KEY`, with row counts verified after.

For the models: predicting country from IP reaches 100% accuracy, but only once the
four octets are feature-engineered as separate numeric features, since the raw IP
string is a unique primary key and no test IP is ever seen in training. Predicting
income from country, gender, age, and banned status tops out at 33.3%, just under a
35% target. Checking whether that was a bad seed or a real ceiling: five random seeds
all land in 0.3286 to 0.3338, logistic regression gives 0.3321, and adding a time
feature does not help. Against a ~12.5% random baseline for eight classes, 33% is real
signal that caps out with the available fields.

### HW7: Apache Beam and Cloud Dataflow

Two Beam pipelines that run unmodified either locally on `DirectRunner` or in the cloud
on `DataflowRunner`, switched by a flag. One finds the top 5 files by incoming and
outgoing links, the other finds the top 5 word trigrams across all 12,000 files.

**Topics:** the Beam programming model (`FlatMap`, `CombinePerKey`, `Top.Of`), side
inputs for joining two results into one report, `ReadFromTextWithFilename` when the
source file matters, and submitting jobs to Dataflow with staging/temp locations, a
worker service account, and an explicit worker count.

Three debugging points: the trigrams pipeline initially crawled because there was no
shuffle boundary after `ReadMatches`, so matched files never spread across workers
(fixed with `beam.Reshuffle()`); the first full run was projected to take hours because
~142M trigram occurrences were crossing the shuffle, fixed by pre-aggregating per file
with a `collections.Counter` before emitting (a local mini-reduce, the same idea as a
combiner); and link counts would not scale past one or two workers under autoscaling,
because Dataflow's autoscaling is driven by data bytes and does not suit a many-tiny-
files workload, fixed by pinning the worker count.

The runtime comparison: local took 42.5s and 37.9s, Dataflow on 8 workers took 12m16s
and 10m16s. Nearly all of that gap is fixed per-job overhead (worker boot, pulling the
~820MB SDK container, teardown), confirmed with a 10-file smoke test that still took
~4 minutes. Dataflow buys horizontal scalability for data that does not fit on one
machine, not a wall clock win on 30MB.

### HW8: Load balancing and failover

Two identical backend VMs in two different zones behind a regional network load
balancer, with failover measured when one goes down.

**Topics:** reserved regional IPs, HTTP health checks, target pools, and forwarding
rules. The health check path had to be `/0.html` rather than `/`, since the server
serves files by name and has nothing at the root. The server reads its own zone from
the GCE metadata server at startup and returns it as an `X-Zone` response header, which
makes it easy to tell which backend answered any given request.

Failover measured with a client running once per second while the service on one VM is
killed: first error at 00:57:49, fully routed to the healthy backend by 00:58:02, about
13 seconds. Recovery after restart took about 28 seconds. Traffic split 44/56 across
the two zones over a stable window.

Also covers why a few stray requests still hit an already unhealthy backend minutes
after failover (the load balancer hashes the connection five-tuple, so an existing
mapping can persist past a health check flag), and a `request_queue_size = 1` setting
inherited from HW4 that was silently dropping connections under concurrent load on
both backends.

### HW9: Containers and Kubernetes

The web server containerized with Docker, pushed to Artifact Registry via Cloud Build,
and deployed to a GKE Autopilot cluster exposed through a LoadBalancer service.

**Topics:** writing a Dockerfile for the service, `gcloud builds submit` to build and
push in one step, creating an Autopilot cluster, and `kubectl create deployment` /
`kubectl expose` with a `--port 80 --target-port 8080` mapping. The container listens
on 8080 rather than 80 because a non-root container cannot bind a privileged port.

Workload Identity is the main concept: the pod has GCS access even before Workload
Identity is configured, because the default node service account carries a broad
Editor role. The correct setup binds a Kubernetes service account to a scoped GCP
service account with `roles/iam.workloadIdentityUser`, annotates the KSA, and attaches
it to the deployment by exporting the deployment YAML, inserting `serviceAccountName`
with `sed`, and reapplying.

Verification: 300 requests from a client VM returned 289 × 200 and 11 × 400, where the
400s came from the provided client's own randomized `X-country` persona header landing
on one of the nine forbidden countries, all 11 confirmed delivered to Pub/Sub.
Container logs land in Cloud Logging under `resource.type="k8s_container"` with the
right severities.

### HW10: Terraform and infrastructure as code

The full stack from HW2, HW4, HW5, and HW8 (bucket, service accounts and IAM, Pub/Sub,
Cloud SQL, two web server VMs, network load balancer, listener VM) rebuilt entirely in
Terraform, tested end to end, and torn down with one command.

**Topics:** HCL structure, splitting config into focused files instead of one
`main.tf`, pinning the provider to an exact version rather than a range, and the
`init` / `validate` / `plan` / `apply` cycle. A `data` source references the existing
HW2 bucket instead of recreating it, `for_each` over zones creates both web server VMs
from one block, and every resource is labelled (`homework = "hw10"`) so they can all be
found and verified in Asset Inventory.

Two design choices stand out: the health check hits a `/healthz` endpoint that never
touches the database, so load balancer probes are excluded from both tables by
construction rather than by filtering later, and schema init uses
`CREATE TABLE IF NOT EXISTS` at startup so both VMs can initialize concurrently without
racing.

Failover tested at about 23 seconds with 6 transient timeouts, then clean for the rest
of the run. `terraform destroy` removed all 20 resources, verified category by category
with `gcloud`, with every other assignment's resources left untouched.

One side note: running a public IP on port 80 draws constant internet scanning. Six
rows of WordPress exploit probes (`wp-login.php` and similar) showed up in the database
before any deliberate test traffic, all correctly answered with 404s.

---

## Topics covered

**Compute**
Cloud Storage, Compute Engine VMs, startup scripts and instance metadata, Cloud Shell,
Cloud Functions (Gen2, HTTP triggered), GKE Autopilot, Docker and Artifact Registry,
Cloud Build

**Networking**
Static and reserved IPs, firewall rules, network load balancers, health checks, target
pools, forwarding rules, failover and recovery timing, multi zone deployment, connection
hashing

**Data**
Cloud SQL for MySQL, Cloud SQL Python Connector, schema design, third normal form and
transitive dependencies, migration queries, SQL aggregate analysis over ~107K rows

**Messaging and events**
Pub/Sub topics and subscriptions, publisher and subscriber patterns, streaming pull,
message acknowledgement, Cloud Scheduler

**Identity and security**
IAM roles and bindings, least privilege service accounts, scoping roles to a single
resource, service account impersonation versus key files versus bare ADC login,
Workload Identity for GKE, short lived tokens, audit logging

**Observability**
Cloud Logging, structured versus plain text logs, severity levels (WARNING, ERROR,
CRITICAL), querying logs with `gcloud logging read`, reading system metrics from
`/proc`

**Data processing**
Apache Beam, DirectRunner and DataflowRunner, shuffle boundaries, combiners and local
pre aggregation, side inputs, worker scaling and autoscaling limits

**Machine learning**
scikit-learn random forests and logistic regression, feature engineering, train/test
splits and stratification, distinguishing real accuracy ceilings from seed variance,
checking for data leakage

**Algorithms**
PageRank with damping and convergence, closeness centrality, BFS, adjacency list versus
matrix tradeoffs, graph construction from raw HTML

**Infrastructure as code**
Terraform and HCL, provider pinning, data sources, `for_each`, resource labelling, full
create and destroy lifecycles

**Operations**
systemd units and cgroups, output buffering, TCP accept backlogs, stress testing and
concurrency limits, performance instrumentation, cost control and resource teardown

## Tools and languages

Python, SQL, Bash, HCL, Docker, `gcloud`, `gsutil`, `kubectl`, Terraform, Apache Beam,
scikit-learn, SQLAlchemy, `uv`, pytest, curl

## Notes

- Every assignment uses a dedicated least privilege service account rather than the
  default compute account or a personal owner credential.
- Secrets (database passwords, connection names) are passed through VM metadata and
  environment variables, never committed. `.env` files are gitignored.
- Each assignment has a cleanup or destroy path, and cloud resources were torn down
  after grading to keep costs near zero. Several assignments stayed within the GCP
  free tier entirely.
