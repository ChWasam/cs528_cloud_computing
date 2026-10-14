#!/bin/bash
# Samples CPU%, memory used (MB), and network bytes/sec on ens4 every 2s.
# Usage: monitor.sh <output_csv> <duration_seconds>
OUT="${1:-monitor.csv}"
DURATION="${2:-185}"
IFACE="ens4"

echo "timestamp,cpu_pct,mem_used_mb,rx_bytes_per_sec,tx_bytes_per_sec" > "$OUT"

read_cpu() {
  awk '/^cpu /{print $2+$3+$4+$5+$6+$7+$8, $5+$6}' /proc/stat
}
read_net() {
  awk -v iface="$IFACE:" '$1==iface{print $2, $10}' /proc/net/dev
}

prev_cpu=($(read_cpu))
prev_net=($(read_net))
end=$((SECONDS + DURATION))

while [ $SECONDS -lt $end ]; do
  sleep 2
  cur_cpu=($(read_cpu))
  cur_net=($(read_net))

  total_delta=$(( cur_cpu[0] - prev_cpu[0] ))
  idle_delta=$(( cur_cpu[1] - prev_cpu[1] ))
  if [ "$total_delta" -gt 0 ]; then
    cpu_pct=$(awk -v t="$total_delta" -v i="$idle_delta" 'BEGIN{printf "%.1f", (1 - i/t) * 100}')
  else
    cpu_pct=0
  fi

  mem_used=$(free -m | awk '/^Mem:/{print $3}')

  rx_delta=$(( cur_net[0] - prev_net[0] ))
  tx_delta=$(( cur_net[1] - prev_net[1] ))
  rx_per_sec=$(( rx_delta / 2 ))
  tx_per_sec=$(( tx_delta / 2 ))

  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ),$cpu_pct,$mem_used,$rx_per_sec,$tx_per_sec" >> "$OUT"

  prev_cpu=("${cur_cpu[@]}")
  prev_net=("${cur_net[@]}")
done
