import json
import threading

from google.api_core.exceptions import NotFound
from google.cloud import pubsub_v1, storage

PROJECT_ID = "ece-528-cloud-computing-507521"
SUBSCRIPTION_NAME = "cs528-hw3-forbidden-requests-sub"
BUCKET_NAME = "bu-cs528-your-chwasam-hw2"
LOG_BLOB_NAME = "forbidden/forbidden_requests.log"

subscriber = pubsub_v1.SubscriberClient()
subscription_path = subscriber.subscription_path(PROJECT_ID, SUBSCRIPTION_NAME)

storage_client = storage.Client(project=PROJECT_ID)
bucket = storage_client.bucket(BUCKET_NAME)

# Pub/Sub delivers messages on background threads; this lock keeps concurrent
# log appends from racing each other and overwriting one another's write.
log_lock = threading.Lock()


def append_to_bucket_log(line: str) -> None:
    """Append one line to the forbidden-requests log file in the bucket."""
    with log_lock:
        blob = bucket.blob(LOG_BLOB_NAME)
        try:
            existing_text = blob.download_as_text()
        except NotFound:
            existing_text = ""
        blob.upload_from_string(existing_text + line + "\n")


def callback(message: pubsub_v1.subscriber.message.Message) -> None:
    data = json.loads(message.data.decode("utf-8"))
    country = data.get("country")
    filename = data.get("filename")

    error_line = f"Forbidden request from {country} for file {filename}"
    print(error_line)

    append_to_bucket_log(error_line)
    message.ack()


streaming_pull_future = subscriber.subscribe(subscription_path, callback=callback)
print(f"Listening for forbidden-country messages on {subscription_path}...\n")

try:
    streaming_pull_future.result()
except KeyboardInterrupt:
    streaming_pull_future.cancel()
    streaming_pull_future.result()

subscriber.close()
