#!/bin/bash
set -ex

APP_DIR=/opt/cs528-hw10-listener
MD_URL="http://metadata.google.internal/computeMetadata/v1/instance/attributes"
md() { curl -s -H "Metadata-Flavor: Google" "$MD_URL/$1"; }

mkdir -p "$APP_DIR"
md main-py > "$APP_DIR/main.py"
md requirements-txt > "$APP_DIR/requirements.txt"

apt-get update
apt-get install -y python3-pip
# --ignore-installed: Ubuntu 24.04 ships typing_extensions via apt/dpkg
# with no pip RECORD file, so a plain upgrade fails trying to uninstall it
# first. Debian 12 (the web-server VMs) doesn't hit this, so it only needs
# fixing here.
pip3 install -r "$APP_DIR/requirements.txt" --break-system-packages --ignore-installed

cat > /etc/systemd/system/cs528-hw10-listener.service <<EOF
[Unit]
Description=CS528 HW10 Pub/Sub Listener

[Service]
ExecStart=/usr/bin/python3 -u $APP_DIR/main.py
Restart=always
Environment=PROJECT_ID=$(md project-id)
Environment=SUBSCRIPTION_NAME=$(md subscription-name)

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now cs528-hw10-listener
systemctl restart cs528-hw10-listener
