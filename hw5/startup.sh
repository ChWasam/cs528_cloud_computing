#!/bin/bash
set -ex

APP_DIR=/opt/cs528-hw5
LOCK_FILE=/var/log/cs528-hw5-startup-done
MD_URL="http://metadata.google.internal/computeMetadata/v1/instance/attributes"
md() { curl -s -H "Metadata-Flavor: Google" "$MD_URL/$1"; }

mkdir -p "$APP_DIR"
md main-py > "$APP_DIR/main.py"
md requirements-txt > "$APP_DIR/requirements.txt"

if [ -f "$LOCK_FILE" ]; then
  echo "Packages already installed — skipping apt/pip install."
else
  apt-get update
  apt-get install -y python3-pip
  # pymysql is a pure-Python MySQL driver (no libmysqlclient needed), and the
  # Cloud SQL Python Connector handles the secure tunnel itself — no system
  # MySQL client package is required on this VM for this driver combination.
  pip3 install -r "$APP_DIR/requirements.txt" --break-system-packages
  touch "$LOCK_FILE"
fi

cat > /etc/systemd/system/cs528-hw5-fileservice.service <<EOF
[Unit]
Description=CS528 HW5 File Service

[Service]
ExecStart=/usr/bin/python3 $APP_DIR/main.py
Restart=always
Environment=INSTANCE_CONNECTION_NAME=$(md instance-connection-name)
Environment=DB_USER=$(md db-user)
Environment=DB_PASS=$(md db-pass)
Environment=DB_NAME=$(md db-name)

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now cs528-hw5-fileservice
systemctl restart cs528-hw5-fileservice
