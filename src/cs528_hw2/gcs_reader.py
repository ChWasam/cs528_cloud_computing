# Read the generated HTML page dataset from Google Cloud Storage

from google.api_core.exceptions import GoogleAPIError, NotFound
from google.cloud import storage

PROJECT_ID = "ece-528-cloud-computing-507521"
BUCKET_NAME = "bu-cs528-your-chwasam-hw2"
BLOB_PREFIX = "data/"


def create_storage_client(project=PROJECT_ID):
    try:
        return storage.Client(project=project)
    except GoogleAPIError as exc:
        raise RuntimeError(f"Failed to create storage client for project '{project}': {exc}") from exc


def get_bucket(client, bucket_name=BUCKET_NAME):
    try:
        return client.bucket(bucket_name)
    except GoogleAPIError as exc:
        raise RuntimeError(f"Failed to access bucket '{bucket_name}': {exc}") from exc


def list_page_blob_names(bucket, prefix=BLOB_PREFIX):
    try:
        return [blob.name for blob in bucket.list_blobs(prefix=prefix) if blob.name.endswith(".html")]
    except GoogleAPIError as exc:
        raise RuntimeError(f"Failed to list files in bucket '{bucket.name}': {exc}") from exc


def read_page_text(bucket, blob_name):
    try:
        blob = bucket.blob(blob_name)
        with blob.open("r") as f:
            return f.read()
    except NotFound as exc:
        raise RuntimeError(f"File '{blob_name}' not found in bucket '{bucket.name}': {exc}") from exc
    except GoogleAPIError as exc:
        raise RuntimeError(f"Failed to read file '{blob_name}': {exc}") from exc
