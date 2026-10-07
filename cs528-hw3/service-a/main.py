import json

import functions_framework
from google.api_core.exceptions import NotFound
from google.cloud import pubsub_v1, storage

PROJECT_ID = "ece-528-cloud-computing-507521"
BUCKET_NAME = "bu-cs528-your-chwasam-hw2"
BLOB_PREFIX = "data/"
FORBIDDEN_TOPIC = "cs528-hw3-forbidden-requests"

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

storage_client = storage.Client()
bucket = storage_client.bucket(BUCKET_NAME)

publisher = pubsub_v1.PublisherClient()
topic_path = publisher.topic_path(PROJECT_ID, FORBIDDEN_TOPIC)


@functions_framework.http
def serve_file(request):
    """HTTP Cloud Function.
    Args:
        request (flask.Request): The request object.
        <https://flask.palletsprojects.com/en/1.1.x/api/#incoming-request-data>
    Returns:
        The response text, or any set of values that can be turned into a
        Response object using `make_response`
        <https://flask.palletsprojects.com/en/1.1.x/api/#flask.make_response>.
    """
    if request.method == "GET":
        filename = request.path.lstrip("/")
    elif request.method == "POST":
        data = request.get_json(silent=True) or {}
        filename = data.get("filename") or request.form.get("filename", "")
    else:
        print(json.dumps({
            "severity": "WARNING",
            "message": "Unsupported method",
            "method": request.method,
            "path": request.path,
        }))
        print("501: " + request.method + " not implemented")
        return "Unsupported method", 501

    # Block requests coming from embargoed countries before serving anything.
    country = request.headers.get("X-country")
    if country in FORBIDDEN_COUNTRIES:
        message = json.dumps({
            "country": country,
            "filename": filename,
            "method": request.method,
            "path": request.path,
        }).encode("utf-8")
        publisher.publish(topic_path, message).result()

        print(json.dumps({
            "severity": "WARNING",
            "message": "Forbidden country",
            "country": country,
            "filename": filename,
            "method": request.method,
            "path": request.path,
        }))
        print("400: request from forbidden country " + country)
        return "Permission denied", 400

    print("Requested file: " + filename)

    blob = bucket.blob(BLOB_PREFIX + filename)
    try:
        content = blob.download_as_text()
    except NotFound:
        print(json.dumps({
            "severity": "WARNING",
            "message": "File not found",
            "filename": filename,
            "method": request.method,
            "path": request.path,
        }))
        print("404: " + filename + " not found")
        return "Not Found", 404

    print("Served file: " + filename)
    return content, 200
