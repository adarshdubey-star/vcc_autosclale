#!/usr/bin/env bash
# Provision script for the local Multipass VM.
# Run this INSIDE the VM via: multipass exec autoscale-local -- bash /home/ubuntu/vm-autoscale/local-vm/setup.sh
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

echo ">>> Updating packages"
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-pip python3-venv git curl stress-ng

echo ">>> Setting up application"
cd /home/ubuntu/vm-autoscale
sudo python3 -m venv /opt/app-venv
sudo /opt/app-venv/bin/pip install --quiet -r app/requirements.txt
sudo chown -R ubuntu:ubuntu /opt/app-venv

echo ">>> Creating systemd service for the Flask app"
sudo tee /etc/systemd/system/demo-app.service > /dev/null <<'EOF'
[Unit]
Description=Auto-Scale Demo Flask App
After=network.target

[Service]
Type=simple
User=ubuntu
Environment=INSTANCE_ID=local-vm
Environment=APP_PORT=5000
WorkingDirectory=/home/ubuntu/vm-autoscale/app
ExecStart=/opt/app-venv/bin/gunicorn -w 4 -b 0.0.0.0:5000 app:app
Restart=always

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable demo-app.service
sudo systemctl restart demo-app.service

echo ">>> Installing Prometheus Node Exporter"
NODE_EXPORTER_VERSION="1.7.0"
cd /tmp
curl -sLO "https://github.com/prometheus/node_exporter/releases/download/v${NODE_EXPORTER_VERSION}/node_exporter-${NODE_EXPORTER_VERSION}.linux-arm64.tar.gz"
tar xzf "node_exporter-${NODE_EXPORTER_VERSION}.linux-arm64.tar.gz"
sudo systemctl stop node-exporter.service 2>/dev/null || true
sudo cp "node_exporter-${NODE_EXPORTER_VERSION}.linux-arm64/node_exporter" /usr/local/bin/

sudo tee /etc/systemd/system/node-exporter.service > /dev/null <<'EOF'
[Unit]
Description=Prometheus Node Exporter
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/node_exporter
Restart=always

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now node-exporter.service

echo ">>> Local VM provisioning complete"
