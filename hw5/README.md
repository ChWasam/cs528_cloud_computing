# HW5 — Command Reference

## Setup

```bash
cd hw5
# fill in hw5/.env first (see .env.example)
./setup.sh
```
Creates/starts Cloud SQL, service accounts, static IP, firewall rule, webserver VM, forbidden-country VM.

Get the webserver's IP (needed for the commands below):
```bash
gcloud compute addresses describe cs528-hw5-webserver-ip --region=us-east1 --format="value(address)"
```

## Database Access

```bash
gcloud sql connect cs528-hw5-sql --user=root
```
First connection may hit `ERROR 2061 ... Authentication requires secure
connection` — fix:
```bash
cat > ~/.my.cnf <<'EOF'
[client]
get-server-public-key=1
EOF
```

## Redeploy Code Changes to the Webserver

After editing `service-a/main.py`:
```bash
gcloud compute instances add-metadata cs528-hw5-webserver --zone=us-east1-b \
  --metadata-from-file=main-py=service-a/main.py
gcloud compute instances reset cs528-hw5-webserver --zone=us-east1-b
```
Verify it's actually up (`systemctl active` alone isn't proof):
```bash
curl -s http://<WEBSERVER_IP>/__stats
```

## Client VMs (for the load test — not part of `setup.sh`/`cleanup.sh`)

**Create:**
```bash
for i in 1 2; do
  gcloud compute instances create cs528-hw5-client-$i \
    --zone=us-east1-b --machine-type=e2-small \
    --image-family=ubuntu-2404-lts-amd64 --image-project=ubuntu-os-cloud \
    --no-service-account --no-scopes
  gcloud compute scp clients/http-client-linux cs528-hw5-client-$i:~/http-client --zone=us-east1-b --tunnel-through-iap
  gcloud compute ssh cs528-hw5-client-$i --zone=us-east1-b --tunnel-through-iap --command="chmod +x ~/http-client"
done
```

**Delete:**
```bash
gcloud compute instances delete cs528-hw5-client-1 cs528-hw5-client-2 --zone=us-east1-b --quiet
```

## Load Test (2 clients × 50,000 requests)

Run on each client VM (same seed on both):
```bash
nohup ~/http-client -d <WEBSERVER_IP> -p 80 -b none -w none -i 11999 -n 50000 -r 528 -t 10 > ~/client1.log 2>&1 &
disown
```

Check progress:
```bash
curl -s http://<WEBSERVER_IP>/__stats
```

## Cloud Function — Hourly DB Auto-Stop Monitor

**Deploy:**
```bash
PROJECT_ID="ece-528-cloud-computing-507521"; REGION="us-east1"

gcloud iam service-accounts create cs528-hw5-db-monitor --display-name="CS528 HW5 DB Auto-Stop Monitor"
gcloud iam service-accounts create cs528-hw5-scheduler-invoker --display-name="CS528 HW5 Scheduler Invoker"
gcloud projects add-iam-policy-binding $PROJECT_ID \
  --member="serviceAccount:cs528-hw5-db-monitor@$PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/cloudsql.editor"

gcloud functions deploy cs528-hw5-db-monitor \
  --gen2 --runtime=python312 --region=$REGION \
  --source=cloud-function --entry-point=stop_db_if_running \
  --trigger-http --no-allow-unauthenticated \
  --service-account="cs528-hw5-db-monitor@$PROJECT_ID.iam.gserviceaccount.com"

FUNCTION_URL=$(gcloud functions describe cs528-hw5-db-monitor --gen2 --region=$REGION --format="value(serviceConfig.uri)")

gcloud functions add-invoker-policy-binding cs528-hw5-db-monitor \
  --gen2 --region=$REGION \
  --member="serviceAccount:cs528-hw5-scheduler-invoker@$PROJECT_ID.iam.gserviceaccount.com"

gcloud services enable cloudscheduler.googleapis.com --project=$PROJECT_ID

gcloud scheduler jobs create http cs528-hw5-db-monitor-hourly \
  --location=$REGION --schedule="0 * * * *" \
  --uri="$FUNCTION_URL" --http-method=GET \
  --oidc-service-account-email="cs528-hw5-scheduler-invoker@$PROJECT_ID.iam.gserviceaccount.com" \
  --oidc-token-audience="$FUNCTION_URL"
```

**Pause while actively working:**
```bash
gcloud scheduler jobs pause cs528-hw5-db-monitor-hourly --location=us-east1
```

**Resume when done:**
```bash
gcloud scheduler jobs resume cs528-hw5-db-monitor-hourly --location=us-east1
```

**Trigger manually / test it:**
```bash
gcloud scheduler jobs run cs528-hw5-db-monitor-hourly --location=us-east1
gcloud sql instances describe cs528-hw5-sql --format="value(state,settings.activationPolicy)"
```

## Complete Teardown

```bash
cd hw5
./cleanup.sh
```
Stops (never deletes) Cloud SQL, deletes the webserver + forbidden-country VMs, firewall rule, static IP, and their two service accounts.

**Not covered by `cleanup.sh`** — delete these separately: client VMs (see
Client VMs section above for the command) and the Cloud Function/Scheduler:
```bash
# Cloud Function + Scheduler job + their service accounts
gcloud scheduler jobs delete cs528-hw5-db-monitor-hourly --location=us-east1 --quiet
gcloud functions delete cs528-hw5-db-monitor --gen2 --region=us-east1 --quiet
gcloud iam service-accounts delete cs528-hw5-db-monitor@ece-528-cloud-computing-507521.iam.gserviceaccount.com --quiet
gcloud iam service-accounts delete cs528-hw5-scheduler-invoker@ece-528-cloud-computing-507521.iam.gserviceaccount.com --quiet
```

**Verify everything is gone (except Cloud SQL, which should show `STOPPED`):**
```bash
gcloud compute instances list --filter="name~cs528-hw5"
gcloud compute addresses list --filter="name~cs528-hw5"
gcloud compute firewall-rules list --filter="name~cs528-hw5"
gcloud iam service-accounts list --filter="email~cs528-hw5"
gcloud functions list --regions=us-east1 --filter="name~cs528-hw5"
gcloud scheduler jobs list --location=us-east1 --filter="name~cs528-hw5"
gcloud sql instances describe cs528-hw5-sql --format="value(name,state)"
```
