#!/bin/bash
# Continuous once-per-second requests against the LB, logging
# timestamp/status/X-Zone, while webserver-a gets stopped partway through.
cd "$(dirname "$0")/.."
LB=34.170.159.217
LOG=evidence/failover-client.log
: > "$LOG"

probe() {
  local ts headers status zone
  ts=$(date +%H:%M:%S.%3N)
  headers=$(curl -s -D - -o /dev/null --max-time 3 "http://$LB/0.html" 2>/dev/null)
  if [ -z "$headers" ]; then
    echo "$ts code=TIMEOUT/ERR" | tee -a "$LOG"
    return
  fi
  status=$(head -1 <<<"$headers" | awk '{print $2}')
  zone=$(grep -i "^X-Zone" <<<"$headers" | tr -d '\r')
  echo "$ts code=$status $zone" | tee -a "$LOG"
}

echo "=== Warm-up: confirming both backends answer ===" | tee -a "$LOG"
for i in $(seq 1 10); do
  probe
  sleep 1
done

echo "=== STOPPING cs528-hw10-webserver-a at $(date +%H:%M:%S.%3N) ===" | tee -a "$LOG"
( gcloud compute instances stop cs528-hw10-webserver-a --zone=us-central1-a >> "$LOG" 2>&1 & )

for i in $(seq 1 90); do
  probe
  sleep 1
done
echo "=== DONE at $(date +%H:%M:%S.%3N) ===" | tee -a "$LOG"
