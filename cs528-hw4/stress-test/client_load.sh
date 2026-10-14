#!/bin/bash
# Runs N concurrent http-client instances against the web server for ~180s.
# Usage: client_load.sh <N> <log_prefix>
N="${1:-1}"
PREFIX="${2:-run}"
DURATION=180

for i in $(seq 1 "$N"); do
  (
    timeout "$DURATION" bash -c '
      while true; do
        ~/http-client -d 35.208.204.196 -p 80 -b none -w none -i 11999 -n 20 -t 5
      done
    '
  ) > "${PREFIX}-client${i}.log" 2>&1 &
done

wait
echo "done"
