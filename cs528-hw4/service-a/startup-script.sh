#!/bin/bash
set -ex

APP_DIR=/opt/cs528-hw4
MD_URL="http://metadata.google.internal/computeMetadata/v1/instance/attributes"

mkdir -p "$APP_DIR"
curl -s -H "Metadata-Flavor: Google" "$MD_URL/main-py" -o "$APP_DIR/main.py"
curl -s -H "Metadata-Flavor: Google" "$MD_URL/requirements-txt" -o "$APP_DIR/requirements.txt"

apt-get update
apt-get install -y python3-pip
pip3 install -r "$APP_DIR/requirements.txt" --break-system-packages

pkill -f "$APP_DIR/main.py" || true
nohup python3 "$APP_DIR/main.py" > /var/log/cs528-hw4-fileservice.log 2>&1 &
