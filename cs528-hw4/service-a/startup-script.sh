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

cat > /etc/systemd/system/cs528-hw4-fileservice.service <<EOF
[Unit]
Description=CS528 HW4 File Service

[Service]
ExecStart=/usr/bin/python3 $APP_DIR/main.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now cs528-hw4-fileservice
systemctl restart cs528-hw4-fileservice
