# VM Auto-Scale: Local VM to Cloud

Auto-scale a local Multipass VM to Google Cloud Platform when CPU or memory
usage exceeds **75 %**.

---

## Repository Structure

```
vm-autoscale/
├── app/                       # Sample Flask application
│   ├── app.py                 #   CPU/memory-intensive endpoints
│   ├── requirements.txt       #   Python dependencies
│   └── stress_test.py         #   Load generator
├── monitoring/
│   ├── monitor.py             # Resource monitoring daemon
│   └── config.yaml            # Thresholds and cloud settings
├── scripts/
│   └── orchestrator.py        # Terraform + deploy bridge
├── cloud/
│   ├── terraform/             # IaC for GCP Compute Engine
│   │   ├── main.tf
│   │   ├── variables.tf
│   │   └── outputs.tf
│   └── deploy.sh              # SCP + SSH app deployment
├── local-vm/
│   ├── create-vm.sh           # Multipass VM creation script
│   └── setup.sh               # VM provisioning (venv, systemd, Gunicorn)
├── docs/
│   └── architecture.md        # Architecture diagrams and data flow
└── README.md
```

---

## Prerequisites

| Tool           | Version  | Purpose                            |
|----------------|----------|------------------------------------|
| Multipass      | >= 1.13  | Local VM hypervisor                |
| Python         | >= 3.10  | Monitoring, orchestration          |
| Terraform      | >= 1.5   | Cloud infrastructure provisioning  |
| gcloud CLI     | latest   | GCP authentication and SCP/SSH     |
| GCP account    | —        | Cloud target for scale-out         |

---

## Step-by-Step Setup

### 1. Clone the Repository

```bash
git clone <YOUR_REPO_URL>
cd vm-autoscale
```

### 2. Configure GCP Credentials

```bash
gcloud auth login
gcloud config set project YOUR_GCP_PROJECT_ID
gcloud auth application-default login
```

### 3. Update Configuration

Edit `monitoring/config.yaml` and set your GCP project ID:

```yaml
cloud:
  project_id: "YOUR_GCP_PROJECT_ID"   # ← change this
```

### 4. Create and Start the Local VM

```bash
bash local-vm/create-vm.sh
```

This creates an Ubuntu 22.04 Multipass VM (`autoscale-local`) with 2 CPUs and
2 GB RAM, installs the Flask app under Gunicorn via systemd, and mounts the
project directory into the VM.

Verify it is running:

```bash
VM_IP=$(multipass info autoscale-local --format csv | tail -1 | cut -d',' -f3)
curl http://${VM_IP}:5000/health
# {"status": "ok", "instance": "local-vm"}
```

### 5. Install Host Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r app/requirements.txt
```

### 6. Initialize Terraform

```bash
cd cloud/terraform
terraform init
cd ../..
```

### 7. Start the Resource Monitor

```bash
source .venv/bin/activate
python monitoring/monitor.py
```

The monitor reads CPU and memory from the Multipass VM (via `/proc/stat` and
`free`) every 10 seconds:

```
2026-03-29 10:00:00  INFO  [OK]     CPU=12.3%  MEM=45.2% (924/1966 MB)  DISK=34.1%
2026-03-29 10:00:10  INFO  [OK]     CPU=15.1%  MEM=44.8% (918/1966 MB)  DISK=34.1%
```

### 8. Trigger Auto-Scaling with the Stress Test

Open a second terminal and launch the load generator inside the VM:

```bash
multipass exec autoscale-local -- sudo systemd-run \
  --unit=stress-test \
  --working-directory=/home/ubuntu/vm-autoscale \
  /opt/app-venv/bin/python app/stress_test.py \
    --threads 4 --rounds 2000000 --duration 300
```

Watch the monitor terminal. After **3 consecutive breaches** (~30 seconds of
sustained > 75 % CPU), you will see:

```
2026-03-29 10:01:00  CRITICAL  Sustained breach — initiating scale-out to cloud
2026-03-29 10:03:30  INFO      Scale-out complete
2026-03-29 10:03:30  INFO      Cloud app: http://<EXTERNAL_IP>:5000
```

### 9. Verify Cloud Deployment

```bash
curl http://<EXTERNAL_IP>:5000/health
# {"status": "ok", "instance": "cloud-vm"}
```

### 10. Scale-In (Automatic or Manual)

**Automatic:** Once the stress test ends and usage drops below 75 % for 6
consecutive checks (~60 s), the monitor triggers `terraform destroy`.

**Manual:**

```bash
python scripts/orchestrator.py scale-in
```

---

## How It Works

1. **Local VM** — Multipass provisions an Ubuntu 22.04 VM with limited resources
   (2 vCPUs, 2 GB RAM) so the 75 % threshold is easy to hit.

2. **Sample Application** — A Flask app served by Gunicorn (4 workers) exposes
   `/compute` (CPU-bound SHA-256 hashing) and `/allocate-memory` endpoints that
   simulate real workloads.

3. **Resource Monitor** (`monitoring/monitor.py`) — Reads CPU usage from
   `/proc/stat` (sampled over 2 seconds) and memory from `free` inside the
   Multipass VM. A breach is declared when either metric exceeds 75 %. After
   **3 consecutive breaches** (configurable), the monitor invokes the
   orchestrator.

4. **Orchestrator** (`scripts/orchestrator.py`) — Runs `terraform apply` to
   create a GCP Compute Engine instance, then uses `gcloud compute scp/ssh` to
   deploy and start the application on the cloud VM.

5. **Scale-In** — When usage remains below the threshold for 6 consecutive
   checks, the orchestrator runs `terraform destroy` to release cloud resources.

---

## Configuration Reference

All settings live in `monitoring/config.yaml`:

| Key                              | Default              | Description                              |
|----------------------------------|----------------------|------------------------------------------|
| `thresholds.cpu_percent`         | `75.0`               | CPU usage threshold (%)                  |
| `thresholds.memory_percent`      | `75.0`               | Memory usage threshold (%)               |
| `thresholds.check_interval`      | `10`                 | Seconds between monitoring checks        |
| `thresholds.sustained_checks`    | `3`                  | Consecutive breaches before scaling       |
| `cloud.project_id`              | —                    | Your GCP project ID                      |
| `cloud.region`                  | `us-central1`        | GCP region                               |
| `cloud.zone`                    | `us-central1-a`      | GCP zone                                 |
| `cloud.machine_type`            | `e2-medium`          | VM size in the cloud                     |
| `cloud.instance_name`           | `autoscale-cloud-vm` | Name of the cloud instance               |

---

## Logs and State

| File                          | Contents                                     |
|-------------------------------|----------------------------------------------|
| `logs/monitor.log`           | Full monitoring history                       |
| `logs/monitor_state.json`    | Current breach count and scaling state        |
| `logs/cloud_state.json`      | Active cloud VM details (IP, name, zone)      |

---

## Architecture Diagram

See [`docs/architecture.md`](docs/architecture.md) for full diagrams and
data-flow descriptions.
