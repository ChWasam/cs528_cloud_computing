import json
import logging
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


class FileServer(HTTPServer):
    # Deliberately small TCP accept backlog (default is 5) so the server
    # actually starts refusing connections under a handful of concurrent
    # clients instead of silently queuing everything.
    request_queue_size = 1


if __name__ == "__main__":
    # Single-threaded on purpose: requests are handled one at a time, so
    # capacity under load is governed by request_queue_size (the TCP accept
    # backlog) rather than being hidden behind per-request threads.
    server = FileServer(("", PORT), FileRequestHandler)
    logging.info("Serving on port %d", PORT)
    server.serve_forever()
