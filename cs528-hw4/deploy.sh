#!/bin/bash
# Creates the web server VM (service A) and the forbidden-country service VM
# (service B), including service accounts, IAM bindings, Pub/Sub, static IP,
# and firewall rule, then starts both programs automatically on boot via
# their startup scripts. Safe to re-run: each gcloud create/binding command
# is wrapped so an "already exists" error doesn't abort the rest.
#
# Usage: edit the variables below (at minimum PROJECT_ID), then:
#   cd cs528-hw4 && ./deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

PROJECT_ID="ece-528-cloud-computing-507521"
REGION="us-central1"
ZONE="us-central1-a"
BUCKET_NAME="bu-cs528-your-chwasam-hw2"

WEBSERVER_VM="cs528-hw4-webserver"
WEBSERVER_SA="cs528-hw4-file-service"
WEBSERVER_IP="cs528-hw4-webserver-ip"
FIREWALL_RULE="cs528-hw4-allow-http"

FORBIDDEN_VM="cs528-hw4-forbidden-service"
FORBIDDEN_SA="cs528-hw4-forbidden-service"
TOPIC="cs528-hw4-forbidden-requests"
SUBSCRIPTION="cs528-hw4-forbidden-requests-sub"

run() { "$@" || echo "  (skipped — already exists)"; }

gcloud config set project "$PROJECT_ID"

echo "== Service accounts =="
run gcloud iam service-accounts create "$WEBSERVER_SA" \
  --display-name="CS528 HW4 File Service"
run gcloud iam service-accounts create "$FORBIDDEN_SA" \
  --display-name="CS528 HW4 Forbidden-Country Service"

echo "== Pub/Sub =="
run gcloud pubsub topics create "$TOPIC"
run gcloud pubsub subscriptions create "$SUBSCRIPTION" --topic="$TOPIC"

echo "== IAM bindings (least privilege) =="
run gcloud storage buckets add-iam-policy-binding "gs://$BUCKET_NAME" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"
run gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/logging.logWriter"
run gcloud pubsub topics add-iam-policy-binding "$TOPIC" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/pubsub.publisher"
run gcloud pubsub subscriptions add-iam-policy-binding "$SUBSCRIPTION" \
  --member="serviceAccount:${FORBIDDEN_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/pubsub.subscriber"

echo "== Networking =="
run gcloud compute addresses create "$WEBSERVER_IP" \
  --region="$REGION" --network-tier=Standard
run gcloud compute firewall-rules create "$FIREWALL_RULE" \
  --direction=INGRESS --action=ALLOW --rules=tcp:80 \
  --source-ranges=0.0.0.0/0 --target-tags=hw4-webserver

echo "== Web server VM =="
run gcloud compute instances create "$WEBSERVER_VM" \
  --zone="$ZONE" \
  --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --address="$WEBSERVER_IP" \
  --network-tier=Standard \
  --service-account="${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --scopes=cloud-platform \
  --tags=hw4-webserver \
  --metadata-from-file=startup-script=service-a/startup-script.sh,main-py=service-a/main.py,requirements-txt=service-a/requirements.txt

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
