import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs

import sqlalchemy
from google.api_core.exceptions import NotFound
from google.cloud import logging as cloud_logging
from google.cloud import pubsub_v1
from google.cloud import storage
from google.cloud.sql.connector import Connector

PROJECT_ID = "ece-528-cloud-computing-507521"
BUCKET_NAME = "bu-cs528-your-chwasam-hw2"
BLOB_PREFIX = "data/"
PORT = 80
FORBIDDEN_TOPIC = "cs528-hw4-forbidden-requests"
# Shared by FileServer's executor and the DB engine's pool — each worker
# thread holds one DB connection open for its whole life (never returned to
# the pool), so the pool must allow at least this many checked-out at once.
MAX_WORKERS = 8

# Countries the US bans export of sensitive cryptographic material to.
FORBIDDEN_COUNTRIES = {
    "North Korea",
    "Iran",
    "Cuba",
    "Myanmar",
    "Iraq",
    "Libya",
    "Sudan",
    "Zimbabwe",
    "Syria",
}

# Cloud SQL connection info — set via VM metadata in startup-script.sh, never
# hardcoded.
INSTANCE_CONNECTION_NAME = os.environ["INSTANCE_CONNECTION_NAME"]
DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ["DB_NAME"]

cloud_logging.Client().setup_logging()

storage_client = storage.Client(project=PROJECT_ID)
bucket = storage_client.bucket(BUCKET_NAME)

publisher = pubsub_v1.PublisherClient()
topic_path = publisher.topic_path(PROJECT_ID, FORBIDDEN_TOPIC)

# Connector + pool are created once at module scope and reused across every
# request — never recreate these inside a request handler.
_connector = Connector()


def _get_db_connection():
    return _connector.connect(
        INSTANCE_CONNECTION_NAME,
        "pymysql",
        user=DB_USER,
        password=DB_PASS,
        db=DB_NAME,
        # Without these, a stuck DB call hangs forever — tying up whatever
        # worker thread is on it. Bounded timeouts turn that into a clean
        # exception instead, which the request handler (see _db_execute
        # below) can recover from.
        connect_timeout=10,
        read_timeout=15,
        write_timeout=15,
    )


db_pool = sqlalchemy.create_engine(
    "mysql+pymysql://",
    creator=_get_db_connection,
    pool_size=MAX_WORKERS,
    max_overflow=0,
)

# Each worker thread gets its own connection, opened once on first use and
# kept open for every request that thread ever handles — never closed and
# reopened per request (that pattern, e.g. `with pool.connect() as c:`,
# throws the connection away on every request, which is the opposite of what
# we want). threading.local() gives each thread its own slot for this.
_thread_local = threading.local()


def _get_thread_db_conn():
    conn = getattr(_thread_local, "conn", None)
    if conn is None:
        conn = db_pool.connect()
        _thread_local.conn = conn
    return conn

_INSERT_REQUEST = sqlalchemy.text(
    "INSERT INTO requests "
    "(country, client_ip, gender, age, income, is_banned, time_of_day, requested_file) "
    "VALUES (:country, :client_ip, :gender, :age, :income, :is_banned, :time_of_day, :requested_file)"
)
_INSERT_ERROR = sqlalchemy.text(
    "INSERT INTO request_errors (time_of_request, requested_file, error_code) "
    "VALUES (:time_of_request, :requested_file, :error_code)"
)


# Cumulative per-stage timing, high-resolution (time.perf_counter) — four
# buckets matching the assignment's categories: parsing/extracting headers,
# reading the file from Cloud Storage, sending the response, and writing to
# the database. Multiple worker threads update this concurrently, so updates
# are protected by a lock. Reset on process restart; read any time via
# GET /__stats.
_TIMINGS = {
    "header_extract": [0.0, 0],  # [total_seconds, count]
    "storage_read": [0.0, 0],
    "send_response": [0.0, 0],
    "db_insert": [0.0, 0],
}
_TIMINGS_LOCK = threading.Lock()


@contextmanager
def _timed(category):
    start = time.perf_counter()
    try:
        yield
    finally:
        elapsed = time.perf_counter() - start
        with _TIMINGS_LOCK:
            _TIMINGS[category][0] += elapsed
            _TIMINGS[category][1] += 1


def _stats_payload():
    stats = {}
    for category, (total, count) in _TIMINGS.items():
        stats[category] = {
            "total_seconds": total,
            "count": count,
            "avg_ms": (total / count * 1000) if count else 0.0,
        }
    return stats


def read_file_from_storage(filename):
    blob = bucket.blob(BLOB_PREFIX + filename)
    return blob.download_as_text()


def _filename_from_post_body(content_type, body):
    if content_type and "application/json" in content_type:
        data = json.loads(body.decode("utf-8") or "{}")
        return data.get("filename", "")
    return parse_qs(body.decode("utf-8")).get("filename", [""])[0]


def extract_request_fields(headers):
    """Pulls the client's simulated persona headers off a request (discovered
    by inspecting real traffic from the provided http-client), with safe
    fallbacks for requests that don't carry them (e.g. manual curl probes)."""
    time_header = headers.get("X-time")
    try:
        time_of_day = datetime.strptime(time_header, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        time_of_day = datetime.now(timezone.utc).replace(tzinfo=None)

    gender = headers.get("X-gender")
    if gender not in ("Male", "Female"):
        gender = "Male"  # schema's ENUM only allows these two values

    return {
        "country": headers.get("X-country", "Unknown"),
        "client_ip": headers.get("X-client-IP", "0.0.0.0"),
        "gender": gender,
        "age": headers.get("X-age", "Unknown"),
        "income": headers.get("X-income", "Unknown"),
        "time_of_day": time_of_day,
    }


def _db_execute(stmt, params):
    """Runs one statement on this thread's own connection and commits. If the
    connection has gone bad (e.g. a prior call timed out mid-request and left
    it broken), gets a fresh one for this thread and retries once rather than
    taking the whole server down with it. Gives up silently after that — a
    single lost row beats a server that can no longer serve any request at
    all."""
    conn = _get_thread_db_conn()
    try:
        conn.execute(stmt, params)
        conn.commit()
        return
    except Exception:
        logging.exception("DB call failed, replacing connection and retrying once")
        try:
            conn.close()
        except Exception:
            pass
        _thread_local.conn = None

    try:
        conn = _get_thread_db_conn()
        conn.execute(stmt, params)
        conn.commit()
    except Exception:
        logging.exception("DB call failed again after reconnect — giving up on this row")
        # Discard this connection too — if we left it cached, the next
        # request on this thread would reuse a connection already proven
        # bad, fail immediately, and lose one more row before recovering.
        try:
            conn.close()
        except Exception:
            pass
        _thread_local.conn = None


def insert_request_row(fields, is_banned, requested_file):
    _db_execute(
        _INSERT_REQUEST,
        {**fields, "is_banned": is_banned, "requested_file": requested_file},
    )


def insert_error_row(requested_file, error_code, time_of_request=None):
    _db_execute(
        _INSERT_ERROR,
        {
            "time_of_request": time_of_request or datetime.now(timezone.utc).replace(tzinfo=None),
            "requested_file": requested_file,
            "error_code": error_code,
        },
    )


class FileRequestHandler(BaseHTTPRequestHandler):
    # Bounds socket reads/writes with this client (both directions — this
    # sets the underlying socket's timeout). Without it, a client that stalls
    # mid-connection (half-dead, never reads the response) makes
    # self.wfile.write() block forever, tying up whatever worker thread is on
    # it — the same class of problem the DB connection timeout prevents.
    timeout = 30

    def do_GET(self):
        if self.path == "/__stats":
            body = json.dumps(_stats_payload(), indent=2).encode("utf-8")
            self._respond(200, body, content_type="application/json")
            return
        self._serve_file(self.path.lstrip("/"))

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)
        filename = _filename_from_post_body(self.headers.get("Content-Type"), body)
        self._serve_file(filename)

    def _serve_file(self, filename):
        with _timed("header_extract"):
            fields = extract_request_fields(self.headers)
            country = fields["country"]
            is_banned = country in FORBIDDEN_COUNTRIES

        if is_banned:
            logging.critical(
                "Forbidden country: %s",
                country,
                extra={
                    "json_fields": {
                        "country": country,
                        "filename": filename,
                        "method": self.command,
                        "path": self.path,
                    }
                },
            )
            message = json.dumps({"country": country, "filename": filename}).encode("utf-8")
            try:
                # Bounded for the same reason as the DB connection and client
                # socket: an unbounded blocking call ties up a worker thread
                # indefinitely.
                publisher.publish(topic_path, message).result(timeout=10)
            except Exception:
                logging.exception("Pub/Sub publish failed or timed out — continuing anyway")
            with _timed("send_response"):
                self._respond(400, b"Permission denied")
            with _timed("db_insert"):
                insert_request_row(fields, is_banned, filename)
                insert_error_row(filename, 400, fields["time_of_day"])
            return

        try:
            with _timed("storage_read"):
                content = read_file_from_storage(filename)
        except NotFound:
            logging.warning(
                "File not found: %s",
                filename,
                extra={"json_fields": {"filename": filename, "method": self.command, "path": self.path}},
            )
            with _timed("send_response"):
                self._respond(404, b"Not Found")
            with _timed("db_insert"):
                insert_request_row(fields, is_banned, filename)
                insert_error_row(filename, 404, fields["time_of_day"])
            return

        with _timed("send_response"):
            self._respond(200, content.encode("utf-8"), content_type="text/html; charset=utf-8")
        with _timed("db_insert"):
            insert_request_row(fields, is_banned, filename)

    def _respond(self, status, body, content_type="text/plain; charset=utf-8"):
        # Swallow send failures here (e.g. BrokenPipeError from a client that
        # already disconnected) instead of letting them propagate out of
        # _serve_file() — a failed response must not skip the db_insert call
        # that comes after it. The request was still received and processed;
        # we want that recorded even if we couldn't deliver the response.
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            logging.exception("Failed to send response (client likely disconnected)")

    def log_message(self, format, *args):
        logging.info("%s - %s", self.address_string(), format % args)

    def log_error(self, format, *args):
        # Only reached via the default send_error(501, ...) path for methods
        # with no do_X handler (GET/POST/404/400 are handled explicitly above
        # and never call send_error). No persona headers to log here, just
        # the error record.
        logging.error(
            "Unsupported method: %s",
            self.command,
            extra={"json_fields": {"method": self.command, "path": self.path}},
        )
        with _timed("db_insert"):
            insert_error_row(self.path.lstrip("/"), 501)


class FileServer(ThreadingMixIn, HTTPServer):
    # HW4 deliberately shrank this to 1 to force failures under light load
    # for its stress test. HW5/6's goal is the opposite — no request should
    # be dropped — so this is raised well above the default (5).
    request_queue_size = 64
    daemon_threads = True

    # ThreadingMixIn by default spawns a brand-new, short-lived thread per
    # request — that thread dies right after, so a DB connection created on
    # it can't be reused for the next request (defeats the point of keeping
    # connections alive). Routing through a fixed-size ThreadPoolExecutor
    # instead reuses the same bounded set of worker threads across every
    # request, so each worker's thread-local DB connection (see
    # _get_thread_db_conn) really does stay open across many requests.
    def __init__(self, *args, max_workers=MAX_WORKERS, **kwargs):
        super().__init__(*args, **kwargs)
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="worker"
        )

    def process_request(self, request, client_address):
        self._executor.submit(self.process_request_thread, request, client_address)


if __name__ == "__main__":
    # Multi-threaded with a bounded worker pool: concurrent requests drain
    # the TCP accept backlog instead of piling up behind one another, so a
    # slow request (e.g. a GCS read) no longer blocks every other request —
    # including ones that would otherwise time out client-side and get
    # dropped before the server ever accepts them.
    server = FileServer(("", PORT), FileRequestHandler)
    logging.info("Serving on port %d", PORT)
    server.serve_forever()
