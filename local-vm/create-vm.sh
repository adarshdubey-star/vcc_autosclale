#!/usr/bin/env bash
# Create a local Ubuntu VM using Multipass (works on Apple Silicon Macs).
# Usage: bash create-vm.sh
set -euo pipefail

VM_NAME="autoscale-local"
CPUS=2
MEMORY="2G"
DISK="10G"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo ">>> Creating Multipass VM: ${VM_NAME} (${CPUS} CPUs, ${MEMORY} RAM, ${DISK} disk)"
multipass launch 22.04 \
  --name "${VM_NAME}" \
  --cpus "${CPUS}" \
  --memory "${MEMORY}" \
  --disk "${DISK}"

echo ">>> Mounting project directory into VM"
multipass mount "${PROJECT_DIR}" "${VM_NAME}:/home/ubuntu/vm-autoscale"

echo ">>> Running setup script inside VM"
multipass exec "${VM_NAME}" -- bash /home/ubuntu/vm-autoscale/local-vm/setup.sh

echo ">>> Getting VM IP address"
VM_IP=$(multipass info "${VM_NAME}" --format csv | tail -1 | cut -d',' -f3)
echo ""
echo "============================================"
echo "  VM created successfully!"
echo "  VM Name : ${VM_NAME}"
echo "  VM IP   : ${VM_IP}"
echo "  App URL : http://${VM_IP}:5000"
echo "============================================"
echo ""
echo "Test it:  curl http://${VM_IP}:5000/health"
echo "SSH in:   multipass shell ${VM_NAME}"
echo "Stop:     multipass stop ${VM_NAME}"
echo "Delete:   multipass delete ${VM_NAME} && multipass purge"
