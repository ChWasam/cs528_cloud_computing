#!/bin/bash
# Usage: cd hw6 && ./run.sh
#
# Full lifecycle: start Cloud SQL -> create training VM + service account ->
# launch the 2-model training program in the background and poll the bucket
# for completion -> stop Cloud SQL -> delete the VM -> print the bucket
# output files to the terminal.
set -euo pipefail
cd "$(dirname "$0")"

set -a
source .env
set +a

PROJECT_ID="ece-528-cloud-computing-507521"
REGION="us-east1"
ZONE="us-east1-b"
BUCKET_NAME="bu-cs528-your-chwasam-hw2"
OUTPUT_PREFIX="hw6-output"

SQL_INSTANCE="cs528-hw5-sql"
VM_NAME="cs528-hw6-trainer"
SA_NAME="cs528-hw6-ml-service"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

MODEL1_FILE="model1_ip_to_country.txt"
MODEL2_FILE="model2_income_prediction.txt"

run() { "$@" || echo "  (skipped — already exists)"; }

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


cleanup_on_exit() {
  echo "== Cleanup (exit trap): stopping Cloud SQL, deleting VM if present =="
  gcloud sql instances patch "$SQL_INSTANCE" --activation-policy=NEVER --quiet || true
  gcloud compute instances delete "$VM_NAME" --zone="$ZONE" --quiet || true
}
trap cleanup_on_exit EXIT

echo "== 1. Start Cloud SQL =="
state=$(gcloud sql instances describe "$SQL_INSTANCE" --format="value(state)")
if [ "$state" != "RUNNABLE" ]; then
  gcloud sql instances patch "$SQL_INSTANCE" --activation-policy=ALWAYS --quiet
  until [ "$(gcloud sql instances describe "$SQL_INSTANCE" --format='value(state)')" = "RUNNABLE" ]; do
    echo "  waiting for Cloud SQL to become RUNNABLE..."
    sleep 10
  done
else
  echo "Instance already running — nothing to do"
fi

echo "== 2. Service account + least-privilege IAM =="
run gcloud iam service-accounts create "$SA_NAME" \
  --display-name="CS528 HW6 ML Training Service"
run_retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/cloudsql.client"
run_retry gcloud storage buckets add-iam-policy-binding "gs://$BUCKET_NAME" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/storage.objectAdmin"

echo "== 3. Create training VM =="
run gcloud compute instances create "$VM_NAME" \
  --zone="$ZONE" --machine-type=e2-medium \
  --image-family=debian-12 --image-project=debian-cloud \
  --service-account="$SA_EMAIL" --scopes=cloud-platform \
  --metadata=instance-connection-name="$INSTANCE_CONNECTION_NAME",db-user="$DB_USER",db-pass="$DB_PASS",db-name="$DB_NAME"


SSH_TIMEOUT="timeout -k 30 600"

echo "== 4. Wait for SSH =="
until $SSH_TIMEOUT gcloud compute ssh "$VM_NAME" --zone="$ZONE" --quiet --command="echo ready" </dev/null >/dev/null 2>&1; do
  echo "  VM not SSH-ready yet, retrying in 10s..."
  sleep 10
done

echo "== 5. Copy training code to VM =="
gcloud compute scp train_models.py requirements.txt "$VM_NAME":~/ --zone="$ZONE" --quiet


DONE_MARKER="gs://$BUCKET_NAME/$OUTPUT_PREFIX/DONE"
gcloud storage rm "$DONE_MARKER" --quiet 2>/dev/null || true

echo "== 6. Install deps + launch training job in the background =="
$SSH_TIMEOUT gcloud compute ssh "$VM_NAME" --zone="$ZONE" --quiet --command='
  set -e
  MD="http://metadata.google.internal/computeMetadata/v1/instance/attributes"
  export INSTANCE_CONNECTION_NAME="$(curl -s -H "Metadata-Flavor: Google" "$MD/instance-connection-name")"
  export DB_USER="$(curl -s -H "Metadata-Flavor: Google" "$MD/db-user")"
  export DB_PASS="$(curl -s -H "Metadata-Flavor: Google" "$MD/db-pass")"
  export DB_NAME="$(curl -s -H "Metadata-Flavor: Google" "$MD/db-name")"
  sudo apt-get update -y
  sudo apt-get install -y python3-pip
  pip3 install --break-system-packages -r requirements.txt
  nohup python3 -u train_models.py > ~/train.log 2>&1 &
  disown
  echo "training launched in background"
' </dev/null

echo "== 6b. Waiting for training to finish (polling bucket for DONE marker) =="
POLL_START=$(date +%s)
MAX_WAIT=1800
until gcloud storage ls "$DONE_MARKER" >/dev/null 2>&1; do
  elapsed=$(( $(date +%s) - POLL_START ))
  if [ "$elapsed" -ge "$MAX_WAIT" ]; then
    echo "  Timed out after ${MAX_WAIT}s waiting for training to finish."
    exit 1
  fi
  echo "  still training... (${elapsed}s elapsed)"
  sleep 15
done
echo "Training finished."

echo "== 7. Stop Cloud SQL =="
gcloud sql instances patch "$SQL_INSTANCE" --activation-policy=NEVER --quiet

echo "== 8. Delete training VM =="
gcloud compute instances delete "$VM_NAME" --zone="$ZONE" --quiet


trap - EXIT

echo "== 9. Print model output from bucket =="
echo "--- gs://$BUCKET_NAME/$OUTPUT_PREFIX/$MODEL1_FILE ---"
gcloud storage cat "gs://$BUCKET_NAME/$OUTPUT_PREFIX/$MODEL1_FILE"
echo "--- gs://$BUCKET_NAME/$OUTPUT_PREFIX/$MODEL2_FILE ---"
gcloud storage cat "gs://$BUCKET_NAME/$OUTPUT_PREFIX/$MODEL2_FILE"

echo "== Done. =="
