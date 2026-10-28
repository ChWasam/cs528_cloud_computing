import json
import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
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
        # Without these, a stuck DB call hangs forever and — since the server
        # is single-threaded with one shared connection — freezes every other
        # request too, including ones that don't touch the database at all.
        # Bounded timeouts turn that into a clean exception instead, which
        # the request handler (see _db_execute below) can recover from.
        connect_timeout=10,
        read_timeout=15,
        write_timeout=15,
    )


db_pool = sqlalchemy.create_engine("mysql+pymysql://", creator=_get_db_connection)

# A single connection, opened once and kept open for the life of the process
# rather than opened/closed per request — avoids re-establishing a connection
# on every insert. Safe to share without locking since FileServer handles one
# request at a time. Not constant — _db_execute() below replaces it with a
# fresh connection if it ever goes bad.
db_conn = db_pool.connect()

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
# the database. Server is single-threaded, so no locking is needed. Reset on
# process restart; read any time via GET /__stats.
_TIMINGS = {
    "header_extract": [0.0, 0],  # [total_seconds, count]
    "storage_read": [0.0, 0],
    "send_response": [0.0, 0],
    "db_insert": [0.0, 0],
}


@contextmanager
def _timed(category):
    start = time.perf_counter()
    try:
        yield
    finally:
        elapsed = time.perf_counter() - start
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
    """Runs one statement on the shared connection and commits. If the
    connection has gone bad (e.g. a prior call timed out mid-request and left
    it broken), gets a fresh one and retries once rather than taking the
    whole server down with it. Gives up silently after that — a single lost
    row beats a server that can no longer serve any request at all."""
    global db_conn
    try:
        db_conn.execute(stmt, params)
        db_conn.commit()
    except Exception:
        logging.exception("DB call failed, replacing connection and retrying once")
        try:
            db_conn.close()
        except Exception:
            pass
        try:
            db_conn = db_pool.connect()
            db_conn.execute(stmt, params)
            db_conn.commit()
        except Exception:
            logging.exception("DB call failed again after reconnect — giving up on this row")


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
    # self.wfile.write() block forever — and since the server is
    # single-threaded, that freezes every other request too, the same class
    # of problem the DB connection timeout was added to prevent.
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
                # socket: an unbounded blocking call on this single-threaded
                # server can freeze every other request too.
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
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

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
        insert_error_row(self.path.lstrip("/"), 501)


class FileServer(HTTPServer):
    # HW4 deliberately shrank this to 1 to force failures under light load
    # for its stress test. HW5's goal is the opposite — most of the 100,000
    # requests from 2 concurrent clients should actually succeed so there's
    # real data to analyze — so this is raised well above the default (5) to
    # give slack for the two clients' requests landing close together on
    # this still-deliberately-single-threaded server.
    request_queue_size = 64


if __name__ == "__main__":
    # Single-threaded on purpose: requests are handled one at a time, so
    # capacity under load is governed by request_queue_size (the TCP accept
    # backlog) rather than being hidden behind per-request threads.
    server = FileServer(("", PORT), FileRequestHandler)
    logging.info("Serving on port %d", PORT)
    server.serve_forever()
