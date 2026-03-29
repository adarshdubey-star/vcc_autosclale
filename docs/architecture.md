# Architecture Design

## System Overview

The system implements a **hybrid local-to-cloud auto-scaling pipeline**. A sample
Flask application runs on a resource-constrained local Multipass VM. A monitoring
daemon continuously measures CPU and memory utilisation by reading `/proc/stat`
and `free` inside the VM. When usage exceeds **75 %** for a sustained period, an
orchestrator provisions a cloud VM on GCP via Terraform, deploys the application,
and makes it available on the cloud.

---

## Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         LOCAL ENVIRONMENT (macOS Host)                   │
│                                                                         │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │            Multipass VM  "autoscale-local"                       │   │
│  │            Ubuntu 22.04  ·  2 vCPUs  ·  2 GB RAM                │   │
│  │                                                                  │   │
│  │  ┌──────────────┐                     ┌─────────────────┐       │   │
│  │  │  Flask App   │                     │  Stress-Test    │       │   │
│  │  │  (Gunicorn)  │◄────── requests ────│  Client         │       │   │
│  │  │  port 5000   │                     │  (stress_test   │       │   │
│  │  │  4 workers   │                     │   .py)          │       │   │
│  │  │ INSTANCE_ID  │                     └─────────────────┘       │   │
│  │  │ = local-vm   │                                                │   │
│  │  └──────────────┘                                                │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│         ▲                                                               │
│         │  multipass exec  ──  reads /proc/stat + free                  │
│         │                                                               │
│  ┌──────┴───────────┐                                                   │
│  │  Resource Monitor │     CPU > 75%  OR  MEM > 75%                     │
│  │  (monitor.py)    │     for 3 consecutive checks                      │
│  │  polls every 10s │─────────────────────────┐                         │
│  └──────────────────┘                         │                         │
│                                               ▼                         │
│                                    ┌────────────────────┐               │
│                                    │   Orchestrator      │              │
│                                    │  (orchestrator.py)  │              │
│                                    │                     │              │
│                                    │  1. terraform apply │              │
│                                    │  2. deploy.sh       │              │
│                                    │  3. health check    │              │
│                                    └──────────┬─────────┘               │
│                                               │                         │
└───────────────────────────────────────────────┼─────────────────────────┘
                                                │
                                                ▼
┌───────────────────────────────────────────────────────────────────────────┐
│                        GOOGLE CLOUD PLATFORM                              │
│                                                                           │
│     ┌───────────────────────────────────────────┐                         │
│     │  Terraform-managed Compute Engine VM       │                        │
│     │  Name: autoscale-cloud-vm                  │                        │
│     │  Type: e2-medium  ·  Ubuntu 22.04          │                        │
│     │                                            │                        │
│     │  ┌──────────────┐   Firewall rule:         │                        │
│     │  │  Flask App   │   tcp/5000 + tcp/22      │                        │
│     │  │  (Gunicorn)  │   open from 0.0.0.0/0    │                        │
│     │  │  port 5000   │                          │                        │
│     │  │ INSTANCE_ID  │                          │                        │
│     │  │ = cloud-vm   │                          │                        │
│     │  └──────────────┘                          │                        │
│     └───────────────────────────────────────────┘                         │
│                                                                           │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## Data Flow

```
              ┌────────────────────────────┐
              │  multipass exec VM --      │
              │  read /proc/stat (2s avg)  │
              │  read free -m              │
              └─────────────┬──────────────┘
                            │  every 10 s
                            ▼
                  ┌──────────────────┐
                  │ Threshold Check  │
                  │ CPU > 75% OR    │
                  │ MEM > 75% ?     │
                  └──┬──────────┬───┘
                NO   │          │  YES
                     │          ▼
                     │   breach_count++
                     │          │
                     │   count >= 3 ?
                     │   ┌──────┴──────┐
                     │   │ NO          │ YES
                     │   │ wait 10s    │
                     │   │             ▼
                     │   │   ┌────────────────────────────────┐
                     │   │   │  Orchestrator                  │
                     │   │   │  1. terraform init + apply     │
                     │   │   │     → creates GCP VM + FW      │
                     │   │   │  2. deploy.sh (gcloud scp/ssh) │
                     │   │   │     → copies app, starts       │
                     │   │   │       Gunicorn on cloud VM     │
                     │   │   │  3. curl health check          │
                     │   │   └──────────┬─────────────────────┘
                     │   │              │
                     │   │              ▼
                     │   │   Cloud VM running app on :5000
                     │   │   scaled_out = true
                     ▼   ▼
              breach_count = 0
              (reset on OK)
                     │
                     ▼
              If scaled_out AND 6 consecutive
              checks below threshold:
                     │
                     ▼
              ┌──────────────────────┐
              │  Scale-In            │
              │  terraform destroy   │
              │  scaled_out = false  │
              └──────────────────────┘
```

---

## Component Summary

| Component           | Technology                  | Purpose                                           |
|---------------------|-----------------------------|---------------------------------------------------|
| Local VM            | Multipass (Ubuntu 22.04)    | Hosts the application under constrained resources  |
| Sample App          | Python / Flask / Gunicorn   | CPU- and memory-intensive demo workload            |
| Resource Monitor    | Python / /proc/stat + free  | Polls CPU & RAM inside VM; detects sustained breaches |
| Orchestrator        | Python + Terraform + gcloud | Provisions / destroys GCP VM; deploys app via SCP  |
| Cloud VM            | GCP Compute Engine          | Receives the scaled-out workload                   |
| Infrastructure Code | Terraform (HCL)             | Declarative cloud resource management              |
| Stress-Test Client  | Python / requests           | Generates artificial load to trigger scaling        |

---

## Scale-In Logic

When the monitor detects **6 consecutive checks** where all metrics are below
the 75 % threshold (~60 seconds of sustained low usage), it triggers the
orchestrator's `scale-in` action, which runs `terraform destroy` to release the
cloud resources and updates the local state file.
