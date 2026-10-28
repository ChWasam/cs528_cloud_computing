#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

PROJECT_ID="ece-528-cloud-computing-507521"
REGION="us-east1"
ZONE="us-east1-b"

SQL_INSTANCE="cs528-hw5-sql"

WEBSERVER_VM="cs528-hw5-webserver"
WEBSERVER_SA="cs528-hw5-file-service"
WEBSERVER_IP="cs528-hw5-webserver-ip"
FIREWALL_RULE="cs528-hw5-allow-http"

FORBIDDEN_VM="cs528-hw5-forbidden-service"
FORBIDDEN_SA="cs528-hw5-forbidden-service"

run() { "$@" || echo "  (skipped — not found or already removed)"; }

gcloud config set project "$PROJECT_ID"

echo "== Cloud SQL: stop (never delete) =="
state=$(gcloud sql instances describe "$SQL_INSTANCE" --format="value(state)" 2>/dev/null || echo "MISSING")
if [ "$state" = "RUNNABLE" ]; then
  gcloud sql instances patch "$SQL_INSTANCE" --activation-policy=NEVER --quiet
elif [ "$state" = "MISSING" ]; then
  echo "  (instance not found — nothing to stop)"
else
  echo "  (already stopped: state=$state)"
fi

echo "== VMs =="
run gcloud compute instances delete "$WEBSERVER_VM" --zone="$ZONE" --quiet
run gcloud compute instances delete "$FORBIDDEN_VM" --zone="$ZONE" --quiet

echo "== Firewall rule =="
run gcloud compute firewall-rules delete "$FIREWALL_RULE" --quiet

echo "== Static IP (explicitly released) =="
run gcloud compute addresses delete "$WEBSERVER_IP" --region="$REGION" --quiet

echo "== Service accounts =="
run gcloud iam service-accounts delete "${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" --quiet
run gcloud iam service-accounts delete "${FORBIDDEN_SA}@${PROJECT_ID}.iam.gserviceaccount.com" --quiet

echo "== Done. Cloud SQL instance is stopped (not deleted) and billing-heavy resources are torn down. =="
