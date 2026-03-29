terraform {
  required_version = ">= 1.5"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 5.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  zone    = var.zone
}

resource "google_compute_firewall" "allow_flask" {
  name    = "allow-flask-5000"
  network = "default"

  allow {
    protocol = "tcp"
    ports    = ["5000", "22"]
  }

  source_ranges = ["0.0.0.0/0"]
  target_tags   = ["autoscale-demo"]
}

resource "google_compute_instance" "cloud_vm" {
  name         = var.instance_name
  machine_type = var.machine_type
  zone         = var.zone
  tags         = ["autoscale-demo"]

  boot_disk {
    initialize_params {
      image = "ubuntu-os-cloud/ubuntu-2204-lts"
      size  = 20
    }
  }

  network_interface {
    network = "default"
    access_config {}            # Gives the VM an external IP
  }

  metadata_startup_script = <<-SCRIPT
    #!/bin/bash
    set -euo pipefail
    export DEBIAN_FRONTEND=noninteractive

    apt-get update -qq
    apt-get install -y -qq python3 python3-pip python3-venv git

    mkdir -p /opt/demo-app
    python3 -m venv /opt/demo-app/venv

    cat > /opt/demo-app/requirements.txt <<'REQ'
    flask>=3.0
    gunicorn>=22.0
    REQ

    /opt/demo-app/venv/bin/pip install --quiet -r /opt/demo-app/requirements.txt

    echo "Startup script complete — app will be deployed via SCP by orchestrator"
  SCRIPT

  labels = {
    purpose = "autoscale-demo"
    managed = "terraform"
  }
}
