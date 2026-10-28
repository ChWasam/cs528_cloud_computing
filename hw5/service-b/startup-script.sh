#!/bin/bash
# service-b (forbidden-country notifier) is unmodified from HW4 — only this
# deployment plumbing (run-once package install) was added, not the app code.
set -ex

APP_DIR=/opt/cs528-hw4-b
LOCK_FILE=/var/log/cs528-hw5-forbidden-startup-done
MD_URL="http://metadata.google.internal/computeMetadata/v1/instance/attributes"

mkdir -p "$APP_DIR"
curl -s -H "Metadata-Flavor: Google" "$MD_URL/main-py" -o "$APP_DIR/main.py"
curl -s -H "Metadata-Flavor: Google" "$MD_URL/requirements-txt" -o "$APP_DIR/requirements.txt"

if [ -f "$LOCK_FILE" ]; then
  echo "Packages already installed — skipping apt/pip install."
else
  apt-get update
  apt-get install -y python3-pip
  pip3 install -r "$APP_DIR/requirements.txt" --break-system-packages
  touch "$LOCK_FILE"
fi

cat > /etc/systemd/system/cs528-hw4-forbidden-service.service <<EOF
[Unit]
Description=CS528 HW4 Forbidden-Country Service

[Service]
ExecStart=/usr/bin/python3 -u $APP_DIR/main.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now cs528-hw4-forbidden-service
systemctl restart cs528-hw4-forbidden-service
