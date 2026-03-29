#!/usr/bin/env bash
# Deploy the Flask application to the cloud VM via gcloud SCP + SSH.
# Usage: ./deploy.sh <EXTERNAL_IP> <GCP_PROJECT> <GCP_ZONE> <INSTANCE_NAME>
set -euo pipefail

EXTERNAL_IP="${1:?Usage: deploy.sh <EXTERNAL_IP> <PROJECT> <ZONE> <INSTANCE>}"
PROJECT="${2:?}"
ZONE="${3:?}"
INSTANCE="${4:?}"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="${SCRIPT_DIR}/../app"

retry() {
    local desc="$1"; shift
    local max=5
    for attempt in $(seq 1 "$max"); do
        echo ">>> ${desc} (attempt ${attempt}/${max})"
        if "$@"; then
            return 0
        fi
        echo ">>> Failed, waiting 15s before retry …"
        sleep 15
    done
    echo ">>> ERROR: ${desc} failed after ${max} attempts"
    return 1
}

retry "Creating target directory on cloud VM" \
  gcloud compute ssh "${INSTANCE}" \
    --project="${PROJECT}" \
    --zone="${ZONE}" \
    --quiet \
    --ssh-flag="-o StrictHostKeyChecking=no" \
    --ssh-flag="-o UserKnownHostsFile=/dev/null" \
    --ssh-flag="-o ConnectTimeout=30" \
    --command="sudo mkdir -p /opt/demo-app && sudo chown -R \$(whoami) /opt/demo-app"

retry "Copying application to cloud VM" \
  gcloud compute scp --recurse \
    "${APP_DIR}" \
    "${INSTANCE}:/opt/demo-app/" \
    --project="${PROJECT}" \
    --zone="${ZONE}" \
    --quiet \
    --scp-flag="-o StrictHostKeyChecking=no" \
    --scp-flag="-o UserKnownHostsFile=/dev/null"

retry "Starting application on cloud VM" \
  gcloud compute ssh "${INSTANCE}" \
    --project="${PROJECT}" \
    --zone="${ZONE}" \
    --quiet \
    --ssh-flag="-o StrictHostKeyChecking=no" \
    --ssh-flag="-o UserKnownHostsFile=/dev/null" \
    --ssh-flag="-o ConnectTimeout=30" \
    --command="
      set -e
      cd /opt/demo-app
      for i in \$(seq 1 30); do
          [ -f venv/bin/pip ] && break
          echo 'Waiting for venv to be ready...'
          sleep 5
      done
      venv/bin/pip install --quiet -r app/requirements.txt
      sudo pkill -f 'gunicorn.*app:app' || true
      sudo pkill -f 'python.*app.py' || true
      sleep 1
      cd /opt/demo-app/app
      export INSTANCE_ID=cloud-vm
      nohup ../venv/bin/gunicorn -w 4 -b 0.0.0.0:5000 app:app > /var/log/demo-app.log 2>&1 &
      echo 'App started with PID '\$!
    "

echo ">>> Waiting for health check"
for i in $(seq 1 30); do
    if curl -sf "http://${EXTERNAL_IP}:5000/health" > /dev/null 2>&1; then
        echo ">>> Cloud VM app is healthy at http://${EXTERNAL_IP}:5000"
        exit 0
    fi
    sleep 5
done

echo "ERROR: Cloud VM app did not become healthy within 150 s"
exit 1
