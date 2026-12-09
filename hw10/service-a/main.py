import json
import logging
import os
import threading
import time
import urllib.request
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

PROJECT_ID = os.environ["PROJECT_ID"]
BUCKET_NAME = os.environ["BUCKET_NAME"]
BLOB_PREFIX = "data/"
PORT = 80
FORBIDDEN_TOPIC = os.environ["FORBIDDEN_TOPIC"]
METADATA_ZONE_URL = "http://metadata.google.internal/computeMetadata/v1/instance/zone"

INSTANCE_CONNECTION_NAME = os.environ["INSTANCE_CONNECTION_NAME"]
DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ["DB_NAME"]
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


def _get_zone():
    # The metadata server returns "projects/<num>/zones/<zone-name>"; only
    # off-GCE (e.g. local testing) is this unreachable.
    try:
        req = urllib.request.Request(METADATA_ZONE_URL, headers={"Metadata-Flavor": "Google"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.read().decode("utf-8").rsplit("/", 1)[-1]
    except Exception:
        return "unknown"


# Fetched once at process start, not per request — the zone never changes
# for the lifetime of a VM. Identifies which backend answered (HW8 pattern),
# used to show responses from both backends during the failover test.
ZONE = _get_zone()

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
        # exception instead, which the request handler can recover from.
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

# --- Schema init: idempotent, safe if both web-server VMs run it at the
# same moment. CREATE TABLE IF NOT EXISTS never drops/recreates a table
# that already holds data, and MySQL handles two concurrent "IF NOT
# EXISTS" calls on the same table without corruption — the try/except
# below just means a rare race's transient error doesn't crash this VM's
# own startup. ---
_SCHEMA_DDL = [
    f"""CREATE TABLE IF NOT EXISTS requests (
        id              BIGINT AUTO_INCREMENT PRIMARY KEY,
        country         VARCHAR(64)  NOT NULL,
        client_ip       VARCHAR(45)  NOT NULL,
        gender          ENUM('Male','Female') NOT NULL,
        age             VARCHAR(10)  NOT NULL,
        income          VARCHAR(16)  NOT NULL,
        is_banned       BOOLEAN      NOT NULL,
        time_of_day     DATETIME     NOT NULL,
        requested_file  VARCHAR(255) NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS request_errors (
        id               BIGINT AUTO_INCREMENT PRIMARY KEY,
        time_of_request  DATETIME     NOT NULL,
        requested_file   VARCHAR(255) NOT NULL,
        error_code       SMALLINT     NOT NULL
    )""",
]


def init_schema():
    try:
        with db_pool.connect() as conn:
            for stmt in _SCHEMA_DDL:
                conn.execute(sqlalchemy.text(stmt))
            conn.commit()
        logging.info("Schema ready (tables created if missing, existing data untouched)")
    except Exception:
        # Another VM likely won the race on the same CREATE TABLE IF NOT
        # EXISTS a moment earlier — not fatal, the tables still end up
        # existing either way. Log and keep starting rather than crash.
        logging.exception("Schema init hit a transient error (likely a concurrent-startup race)")


# Each worker thread gets its own connection, opened once on first use and
# kept open for every request that thread ever handles.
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


def read_file_from_storage(filename):
    blob = bucket.blob(BLOB_PREFIX + filename)
    return blob.download_as_text()


def _filename_from_post_body(content_type, body):
    if content_type and "application/json" in content_type:
        data = json.loads(body.decode("utf-8") or "{}")
        return data.get("filename", "")
    return parse_qs(body.decode("utf-8")).get("filename", [""])[0]


def extract_request_fields(headers):
    """Pulls the client's simulated persona headers off a request (same
    shape as the provided http-client), with safe fallbacks for requests
    that don't carry them (e.g. manual curl probes)."""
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
    connection has gone bad, gets a fresh one for this thread and retries
    once rather than taking the whole server down with it."""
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
    timeout = 30

    def do_GET(self):
        # The load balancer's health check hits this path. It never reaches
        # _serve_file, so it's never logged to either DB table — this is
        # what "exclude health probes" means in practice, not a User-Agent
        # check layered on top of the real request path.
        if self.path == "/healthz":
            self._respond(200, b"OK")
            return
        self._serve_file(self.path.lstrip("/"))

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)
        filename = _filename_from_post_body(self.headers.get("Content-Type"), body)
        self._serve_file(filename)

    def _serve_file(self, filename):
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
                publisher.publish(topic_path, message).result(timeout=10)
            except Exception:
                logging.exception("Pub/Sub publish failed or timed out — continuing anyway")
            self._respond(400, b"Permission denied")
            insert_request_row(fields, is_banned, filename)
            insert_error_row(filename, 400, fields["time_of_day"])
            return

        try:
            content = read_file_from_storage(filename)
        except NotFound:
            logging.warning(
                "File not found: %s",
                filename,
                extra={"json_fields": {"filename": filename, "method": self.command, "path": self.path}},
            )
            self._respond(404, b"Not Found")
            insert_request_row(fields, is_banned, filename)
            insert_error_row(filename, 404, fields["time_of_day"])
            return

        self._respond(200, content.encode("utf-8"), content_type="text/html; charset=utf-8")
        insert_request_row(fields, is_banned, filename)

    def _respond(self, status, body, content_type="text/plain; charset=utf-8"):
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            logging.exception("Failed to send response (client likely disconnected)")

    def send_response(self, code, message=None):
        # Overridden so the header lands on every response, including the
        # default 501 path (send_error -> send_response) for methods with
        # no do_X handler.
        super().send_response(code, message)
        self.send_header("X-Zone", ZONE)

    def log_message(self, format, *args):
        logging.info("%s - %s", self.address_string(), format % args)

    def log_error(self, format, *args):
        # Only reached via the default send_error(501, ...) path for methods
        # with no do_X handler (GET/POST/404/400 are handled explicitly
        # above and never call send_error).
        logging.error(
            "Unsupported method: %s",
            self.command,
            extra={"json_fields": {"method": self.command, "path": self.path}},
        )
        fields = extract_request_fields(self.headers)
        requested_file = self.path.lstrip("/")
        insert_request_row(fields, fields["country"] in FORBIDDEN_COUNTRIES, requested_file)
        insert_error_row(requested_file, 501, fields["time_of_day"])


class FileServer(ThreadingMixIn, HTTPServer):
    request_queue_size = 64
    daemon_threads = True

    def __init__(self, *args, max_workers=MAX_WORKERS, **kwargs):
        super().__init__(*args, **kwargs)
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="worker")

    def process_request(self, request, client_address):
        self._executor.submit(self.process_request_thread, request, client_address)


if __name__ == "__main__":
    init_schema()
    server = FileServer(("", PORT), FileRequestHandler)
    logging.info("Serving on port %d", PORT)
    server.serve_forever()
