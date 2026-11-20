#!/bin/bash
set -ex

PROJECT_ID="ece-528-cloud-computing-507521"
BUCKET_NAME="bu-cs528-your-chwasam-hw2"
REGION="us-central1"
ZONE_A="us-central1-a"
ZONE_B="us-central1-b"
SA="cs528-hw8-file-service@${PROJECT_ID}.iam.gserviceaccount.com"

# --- Service account for the backend VMs ---
gcloud iam service-accounts create cs528-hw8-file-service \
  --display-name="CS528 HW8 File Service"

gcloud storage buckets add-iam-policy-binding "gs://${BUCKET_NAME}" \
  --member="serviceAccount:${SA}" --role="roles/storage.objectViewer"

gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SA}" --role="roles/logging.logWriter"

gcloud pubsub topics add-iam-policy-binding cs528-hw4-forbidden-requests \
  --member="serviceAccount:${SA}" --role="roles/pubsub.publisher"

# --- Firewall rule and two backend VMs, one per zone, same region ---
gcloud compute firewall-rules create cs528-hw8-allow-http \
  --direction=INGRESS --action=ALLOW --rules=tcp:80 \
  --source-ranges=0.0.0.0/0 --target-tags=cs528-hw8-lb

gcloud compute instances create cs528-hw8-webserver-a \
  --zone="$ZONE_A" --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --service-account="$SA" --scopes=cloud-platform --tags=cs528-hw8-lb \
  --metadata-from-file=startup-script=service-a/startup-script.sh,main-py=service-a/main.py,requirements-txt=service-a/requirements.txt

gcloud compute instances create cs528-hw8-webserver-b \
  --zone="$ZONE_B" --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --service-account="$SA" --scopes=cloud-platform --tags=cs528-hw8-lb \
  --metadata-from-file=startup-script=service-a/startup-script.sh,main-py=service-a/main.py,requirements-txt=service-a/requirements.txt

# --- Network Load Balancer: reserved IP, health check, target pool, forwarding rule ---
gcloud compute addresses create cs528-hw8-lb-ip --region="$REGION"

# Request path is /0.html (a real file in the bucket) rather than the
# default /, since the server serves files by name and has no file at /.
gcloud compute http-health-checks create cs528-hw8-basic-check \
  --port=80 --request-path=/0.html

gcloud compute target-pools create cs528-hw8-pool \
  --region="$REGION" --http-health-check=cs528-hw8-basic-check

gcloud compute target-pools add-instances cs528-hw8-pool \
  --instances=cs528-hw8-webserver-a --instances-zone="$ZONE_A"
gcloud compute target-pools add-instances cs528-hw8-pool \
  --instances=cs528-hw8-webserver-b --instances-zone="$ZONE_B"
# Instances in different zones must be added in separate calls, each with
# its own --instances-zone -- a single combined call silently mis-tags the
# second instance under the first instance's zone.

gcloud compute forwarding-rules create cs528-hw8-lb-rule \
  --region="$REGION" --ports=80 \
  --address=cs528-hw8-lb-ip --target-pool=cs528-hw8-pool
