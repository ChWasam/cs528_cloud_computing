#!/bin/bash
# Builds the web server container, pushes it to Artifact Registry, creates a
# GKE Autopilot cluster, deploys and exposes it, and fixes up the cluster's
# identity/permissions (Workload Identity) with sed instead of a manual YAML
# edit. Safe to re-run: each create command is wrapped so an "already
# exists" error doesn't abort the rest, and the sed step only runs if the
# deployment isn't already patched.
#
# Usage: cd hw9 && ./deploy.sh
set -euo pipefail
cd "$(dirname "$0")"

PROJECT_ID="ece-528-cloud-computing-507521"
REGION="us-central1"
BUCKET_NAME="bu-cs528-your-chwasam-hw2"

REPO="cs528-hw9-docker-repo"
IMAGE="us-central1-docker.pkg.dev/${PROJECT_ID}/${REPO}/webserver:v1"
CLUSTER="cs528-hw9-cluster"
DEPLOYMENT="hello-server"

TOPIC="cs528-hw9-forbidden-requests"
SUBSCRIPTION="cs528-hw9-forbidden-requests-sub"
WEBSERVER_SA="cs528-hw9-webserver"
KSA="cs528-hw9-ksa"

run() { "$@" || echo "  (skipped — already exists)"; }

gcloud config set project "$PROJECT_ID"

echo "== Artifact Registry + container image =="
run gcloud artifacts repositories create "$REPO" \
  --repository-format=docker --location="$REGION" \
  --description="CS528 HW9 docker repo"
gcloud builds submit service-a --region="$REGION" --tag "$IMAGE"

echo "== Pub/Sub =="
run gcloud pubsub topics create "$TOPIC"
run gcloud pubsub subscriptions create "$SUBSCRIPTION" --topic="$TOPIC"

echo "== Service account for the web server pod =="
run gcloud iam service-accounts create "$WEBSERVER_SA" \
  --display-name="CS528 HW9 Web Server"
run gcloud storage buckets add-iam-policy-binding "gs://$BUCKET_NAME" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"
run gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/logging.logWriter"
run gcloud pubsub topics add-iam-policy-binding "$TOPIC" \
  --member="serviceAccount:${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role="roles/pubsub.publisher"

echo "== GKE Autopilot cluster =="
run gcloud container clusters create-auto "$CLUSTER" --location="$REGION"
gcloud container clusters get-credentials "$CLUSTER" --location="$REGION"

echo "== Workload Identity: bind a Kubernetes service account to the GCP one =="
run kubectl create serviceaccount "$KSA"
run gcloud iam service-accounts add-iam-policy-binding \
  "${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --role roles/iam.workloadIdentityUser \
  --member "serviceAccount:${PROJECT_ID}.svc.id.goog[default/${KSA}]"
kubectl annotate serviceaccount "$KSA" \
  "iam.gke.io/gcp-service-account=${WEBSERVER_SA}@${PROJECT_ID}.iam.gserviceaccount.com" \
  --overwrite

echo "== Deployment + LoadBalancer service =="
run kubectl create deployment "$DEPLOYMENT" --image="$IMAGE"
run kubectl expose deployment "$DEPLOYMENT" --type=LoadBalancer --port 80 --target-port 8080

echo "== Fix up cluster identity/permissions: attach the K8s service account"
echo "   to the deployment with sed, no manual YAML editing =="
kubectl get deployment "$DEPLOYMENT" -o yaml > myconfig.yaml
if ! grep -q "serviceAccountName: $KSA" myconfig.yaml; then
  SED_INPLACE=(-i)
  [[ "$OSTYPE" == darwin* ]] && SED_INPLACE=(-i '')
  sed "${SED_INPLACE[@]}" "/^      containers:/i\\
      serviceAccountName: ${KSA}
" myconfig.yaml
fi
kubectl apply -f myconfig.yaml
rm -f myconfig.yaml

echo "== Done. Waiting for the external IP (can take a minute or two) =="
for i in $(seq 1 24); do
  IP=$(kubectl get service "$DEPLOYMENT" -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null || true)
  if [[ -n "$IP" ]]; then
    echo "External IP: $IP"
    break
  fi
  sleep 5
done
kubectl get service "$DEPLOYMENT"
