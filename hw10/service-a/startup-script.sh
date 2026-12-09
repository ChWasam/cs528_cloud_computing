#!/bin/bash
set -ex

APP_DIR=/opt/cs528-hw10-webserver
MD_URL="http://metadata.google.internal/computeMetadata/v1/instance/attributes"
md() { curl -s -H "Metadata-Flavor: Google" "$MD_URL/$1"; }

mkdir -p "$APP_DIR"
md main-py > "$APP_DIR/main.py"
md requirements-txt > "$APP_DIR/requirements.txt"

apt-get update
apt-get install -y python3-pip
pip3 install -r "$APP_DIR/requirements.txt" --break-system-packages

cat > /etc/systemd/system/cs528-hw10-webserver.service <<EOF
[Unit]
Description=CS528 HW10 Web Server

[Service]
ExecStart=/usr/bin/python3 $APP_DIR/main.py
Restart=always
Environment=PROJECT_ID=$(md project-id)
Environment=BUCKET_NAME=$(md bucket-name)
Environment=FORBIDDEN_TOPIC=$(md forbidden-topic)
Environment=INSTANCE_CONNECTION_NAME=$(md instance-connection-name)
Environment=DB_USER=$(md db-user)
Environment=DB_PASS=$(md db-pass)
Environment=DB_NAME=$(md db-name)

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now cs528-hw10-webserver
systemctl restart cs528-hw10-webserver
