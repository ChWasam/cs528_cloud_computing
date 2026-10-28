import functions_framework
from google.auth import default
from googleapiclient import discovery

PROJECT_ID = "ece-528-cloud-computing-507521"
INSTANCE_ID = "cs528-hw5-sql"


@functions_framework.http
def stop_db_if_running(request):
    credentials, _ = default()
    service = discovery.build("sqladmin", "v1beta4", credentials=credentials)

    instance = service.instances().get(project=PROJECT_ID, instance=INSTANCE_ID).execute()
    state = instance.get("state")
    settings = instance.get("settings", {})
    activation_policy = settings.get("activationPolicy")

    if state == "RUNNABLE" and activation_policy != "NEVER":
        settings["activationPolicy"] = "NEVER"
        service.instances().patch(
            project=PROJECT_ID,
            instance=INSTANCE_ID,
            body={"settings": settings},
        ).execute()
        return f"Instance {INSTANCE_ID} was running — stopped it.\n", 200

    return (
        f"Instance {INSTANCE_ID} state={state}, "
        f"activationPolicy={activation_policy} — nothing to do.\n",
        200,
    )
