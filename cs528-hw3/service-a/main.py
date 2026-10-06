import functions_framework
from google.cloud import storage

BUCKET_NAME = "bu-cs528-your-chwasam-hw2"
BLOB_PREFIX = "data/"

storage_client = storage.Client()
bucket = storage_client.bucket(BUCKET_NAME)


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
        print("Unsupported method: " + request.method)
        return "Unsupported method", 501

    print("Requested file: " + filename)

    blob = bucket.blob(BLOB_PREFIX + filename)
    content = blob.download_as_text()

    print("Served file: " + filename)
    return content, 200
