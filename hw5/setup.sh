#!/bin/bash

# Usage: cd cs528-hw5 && ./setup.sh
set -euo pipefail
cd "$(dirname "$0")"

# Secrets (DB_USER/DB_PASS/DB_NAME/INSTANCE_CONNECTION_NAME) come from .env,
# which is gitignored and never committed — see .env.example.
set -a
source .env
set +a

PROJECT_ID="ece-528-cloud-computing-507521"
REGION="us-east1"
ZONE="us-east1-b"
BUCKET_NAME="bu-cs528-your-chwasam-hw2"

SQL_INSTANCE="cs528-hw5-sql"

WEBSERVER_VM="cs528-hw5-webserver"
WEBSERVER_SA="cs528-hw5-file-service"
WEBSERVER_IP="cs528-hw5-webserver-ip"
FIREWALL_RULE="cs528-hw5-allow-http"

FORBIDDEN_VM="cs528-hw5-forbidden-service"
FORBIDDEN_SA="cs528-hw5-forbidden-service"
TOPIC="cs528-hw4-forbidden-requests"
SUBSCRIPTION="cs528-hw4-forbidden-requests-sub"

run() { "$@" || echo "  (skipped — already exists)"; }

# IAM bindings on a just-created service account can fail with "does not
# exist" for a few seconds while the SA propagates — not a real "already
# exists" case, so plain run() would silently mask a binding that actually
# never got applied. Retry those specifically instead.
run_retry() {
  local attempt=1 max=6 delay=5
  until "$@"; do
    if [ "$attempt" -ge "$max" ]; then
      echo "  (gave up after $attempt attempts — check this binding manually)"
      return 0
    fi
    echo "  (attempt $attempt failed, likely IAM propagation delay — retrying in ${delay}s)"
    sleep "$delay"
    attempt=$((attempt + 1))
  done
}

gcloud config set project "$PROJECT_ID"

echo "== Cloud SQL =="
ensure_cloud_sql() {
  if gcloud sql instances describe "$SQL_INSTANCE" >/dev/null 2>&1; then
    state=$(gcloud sql instances describe "$SQL_INSTANCE" --format="value(state)")
    if [ "$state" != "RUNNABLE" ]; then
      echo "Instance exists but is stopped — starting it"
      gcloud sql instances patch "$SQL_INSTANCE" --activation-policy=ALWAYS --quiet
    else
      echo "Instance already running — nothing to do"
    fi
  else
    echo "Instance not found — creating (normally this is done once by hand in the console)"
    gcloud sql instances create "$SQL_INSTANCE" \
      --database-version=MYSQL_8_4 --edition=ENTERPRISE --tier=db-custom-4-16384 \
      --region="$REGION" --availability-type=ZONAL --storage-type=SSD --storage-size=10GB \
      --root-password="$DB_PASS" --no-deletion-protection
  fi
}
ensure_cloud_sql

echo "== Database schema (idempotent — safe even if tables already exist) =="
python3 setup_schema.py

echo "== Service accounts =="
run gcloud iam service-accounts create "$WEBSERVER_SA" \
  --display-name="CS528 HW5 File Service"
run gcloud iam service-accounts create "$FORBIDDEN_SA" \
  --display-name="CS528 HW5 Forbidden-Country Service"

echo "== Pub/Sub (reusing HW4's topic/subscription) =="
run gcloud pubsub topics create "$TOPIC"
run gcloud pubsub subscriptions create "$SUBSCRIPTION" --topic="$TOPIC"

echo "== IAM bindings (least privilege) =="
run_retry gcloud storage buckets add-iam-policy-binding "gs://$BUCKET_NAME" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"
run_retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/logging.logWriter"
run_retry gcloud pubsub topics add-iam-policy-binding "$TOPIC" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/pubsub.publisher"
run_retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/cloudsql.client"
run_retry gcloud pubsub subscriptions add-iam-policy-binding "$SUBSCRIPTION" \
  --member="serviceAccount:${FORBIDDEN_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/pubsub.subscriber"

echo "== Networking =="
run gcloud compute addresses create "$WEBSERVER_IP" \
  --region="$REGION" --network-tier=Standard
run gcloud compute firewall-rules create "$FIREWALL_RULE" \
  --direction=INGRESS --action=ALLOW --rules=tcp:80 \
  --source-ranges=0.0.0.0/0 --target-tags=hw5-webserver

echo "== Web server VM =="
run gcloud compute instances create "$WEBSERVER_VM" \
  --zone="$ZONE" \
  --machine-type=e2-medium \
  --image-family=debian-12 --image-project=debian-cloud \
  --address="$WEBSERVER_IP" \
  --network-tier=Standard \
  --service-account="${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --scopes=cloud-platform \
  --tags=hw5-webserver \
  --metadata-from-file=startup-script=startup.sh,main-py=service-a/main.py,requirements-txt=service-a/requirements.txt \
  --metadata=instance-connection-name="$INSTANCE_CONNECTION_NAME",db-user="$DB_USER",db-pass="$DB_PASS",db-name="$DB_NAME"

echo "== Forbidden-country service VM =="
run gcloud compute instances create "$FORBIDDEN_VM" \
  --zone="$ZONE" \
  --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --service-account="${FORBIDDEN_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --scopes=cloud-platform \
  --metadata-from-file=startup-script=service-b/startup-script.sh,main-py=service-b/main.py,requirements-txt=service-b/requirements.txt

echo "== Done. Web server static IP: =="
gcloud compute addresses describe "$WEBSERVER_IP" --region="$REGION" --format="value(address)"
