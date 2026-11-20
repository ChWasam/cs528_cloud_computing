import json
import logging
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from google.api_core.exceptions import NotFound
from google.cloud import logging as cloud_logging
from google.cloud import pubsub_v1
from google.cloud import storage

PROJECT_ID = "ece-528-cloud-computing-507521"
BUCKET_NAME = "bu-cs528-your-chwasam-hw2"
BLOB_PREFIX = "data/"
PORT = 80
FORBIDDEN_TOPIC = "cs528-hw4-forbidden-requests"
METADATA_ZONE_URL = "http://metadata.google.internal/computeMetadata/v1/instance/zone"


def _get_zone():
    # The metadata server returns "projects/<num>/zones/<zone-name>"; only
    # off-GCE (e.g. local DirectRunner-style testing) is this unreachable.
    try:
        req = urllib.request.Request(METADATA_ZONE_URL, headers={"Metadata-Flavor": "Google"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.read().decode("utf-8").rsplit("/", 1)[-1]
    except Exception:
        return "unknown"


# Fetched once at process start, not per request — the zone never changes
# for the lifetime of a VM.
ZONE = _get_zone()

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

cloud_logging.Client().setup_logging()

storage_client = storage.Client(project=PROJECT_ID)
bucket = storage_client.bucket(BUCKET_NAME)

publisher = pubsub_v1.PublisherClient()
topic_path = publisher.topic_path(PROJECT_ID, FORBIDDEN_TOPIC)


def _filename_from_post_body(content_type, body):
    if content_type and "application/json" in content_type:
        data = json.loads(body.decode("utf-8") or "{}")
        return data.get("filename", "")
    return parse_qs(body.decode("utf-8")).get("filename", [""])[0]


class FileRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self._serve_file(self.path.lstrip("/"))

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)
        filename = _filename_from_post_body(self.headers.get("Content-Type"), body)
        self._serve_file(filename)

    def _serve_file(self, filename):
        country = self.headers.get("X-country")
        if country in FORBIDDEN_COUNTRIES:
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
            publisher.publish(topic_path, message).result()
            self._respond(400, b"Permission denied")
            return

        blob = bucket.blob(BLOB_PREFIX + filename)
        try:
            content = blob.download_as_text()
        except NotFound:
            logging.warning(
                "File not found: %s",
                filename,
                extra={"json_fields": {"filename": filename, "method": self.command, "path": self.path}},
            )
            self._respond(404, b"Not Found")
            return

        self._respond(200, content.encode("utf-8"), content_type="text/html; charset=utf-8")

    def _respond(self, status, body, content_type="text/plain; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_response(self, code, message=None):
        # Overridden (rather than only adding this in _respond) so the
        # header lands on every response, including the default 501 path
        # (send_error -> send_response) for methods with no do_X handler.
        super().send_response(code, message)
        self.send_header("X-Zone", ZONE)

    def log_message(self, format, *args):
        logging.info("%s - %s", self.address_string(), format % args)

    def log_error(self, format, *args):
        # Only reached via the default send_error(501, ...) path for methods
        # with no do_X handler (GET/POST/404 are handled explicitly above and
        # never call send_error).
        logging.error(
            "Unsupported method: %s",
            self.command,
            extra={"json_fields": {"method": self.command, "path": self.path}},
        )


if __name__ == "__main__":
    # HW4 shrank the TCP accept backlog to 1 on purpose, to force failures
    # under light load for its own stress test. HW8 sits this server behind
    # a load balancer whose health-check probes and real client traffic hit
    # it concurrently, so that override is removed here — stdlib's default
    # backlog (5) is used instead.
    server = HTTPServer(("", PORT), FileRequestHandler)
    logging.info("Serving on port %d", PORT)
    server.serve_forever()
