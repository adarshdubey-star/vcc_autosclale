"""
Orchestrator: bridges the resource monitor and cloud infrastructure.

Commands
--------
  scale-out   Provision a GCP VM via Terraform, deploy the app, print the IP.
  scale-in    Destroy the cloud VM via Terraform.
  status      Show current Terraform state.
"""

import json
import logging
import os
import pathlib
import subprocess
import sys
import time

import yaml

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
TERRAFORM_DIR = BASE_DIR / "cloud" / "terraform"
CONFIG_PATH = BASE_DIR / "monitoring" / "config.yaml"
DEPLOY_SCRIPT = BASE_DIR / "cloud" / "deploy.sh"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  [orchestrator] %(message)s",
)
log = logging.getLogger("orchestrator")


def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def terraform(command: str, extra_args: list[str] | None = None, capture=True):
    """Run a Terraform CLI command inside the terraform directory."""
    cmd = ["terraform", command] + (extra_args or [])
    log.info("Running: %s", " ".join(cmd))
    result = subprocess.run(
        cmd,
        cwd=TERRAFORM_DIR,
        capture_output=capture,
        text=True,
    )
    if result.returncode != 0:
        log.error("Terraform failed: %s", result.stderr if capture else "(see output)")
    result.check_returncode()
    return result


def terraform_output(key: str) -> str:
    result = terraform("output", ["-raw", key], capture=True)
    return result.stdout.strip()


def scale_out():
    config = load_config()
    cloud = config["cloud"]

    log.info("=== SCALE-OUT: Provisioning cloud VM ===")

    terraform("init", ["-input=false"])

    terraform("apply", [
        "-auto-approve",
        "-input=false",
        f"-var=project_id={cloud['project_id']}",
        f"-var=region={cloud['region']}",
        f"-var=zone={cloud['zone']}",
        f"-var=machine_type={cloud['machine_type']}",
        f"-var=instance_name={cloud['instance_name']}",
    ])

    external_ip = terraform_output("instance_external_ip")
    instance_name = terraform_output("instance_name")
    zone = terraform_output("instance_zone")

    log.info("Cloud VM created: %s (%s)", instance_name, external_ip)

    log.info("Waiting 90 s for VM startup script to finish …")
    time.sleep(90)

    log.info("Deploying application to cloud VM …")
    deploy_result = subprocess.run(
        [
            "bash",
            str(DEPLOY_SCRIPT),
            external_ip,
            cloud["project_id"],
            zone,
            instance_name,
        ],
        capture_output=True,
        text=True,
    )
    if deploy_result.returncode != 0:
        log.error("Deploy failed (exit %d): %s", deploy_result.returncode, deploy_result.stderr.strip() or deploy_result.stdout.strip())
        deploy_result.check_returncode()

    log.info("=== SCALE-OUT COMPLETE ===")
    log.info("Cloud app available at: http://%s:5000", external_ip)

    state_file = BASE_DIR / "logs" / "cloud_state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    with open(state_file, "w") as f:
        json.dump({
            "instance_name": instance_name,
            "external_ip": external_ip,
            "zone": zone,
            "project_id": cloud["project_id"],
            "timestamp": time.time(),
        }, f, indent=2)

    return external_ip


def scale_in():
    config = load_config()
    cloud = config["cloud"]

    log.info("=== SCALE-IN: Destroying cloud VM ===")
    try:
        terraform("destroy", [
            "-auto-approve",
            "-input=false",
            f"-var=project_id={cloud['project_id']}",
            f"-var=region={cloud['region']}",
            f"-var=zone={cloud['zone']}",
            f"-var=machine_type={cloud['machine_type']}",
            f"-var=instance_name={cloud['instance_name']}",
        ])
    except subprocess.CalledProcessError:
        log.warning("Terraform destroy failed — clearing state to recover")
        subprocess.run(
            ["terraform", "state", "rm", "google_compute_instance.cloud_vm"],
            cwd=TERRAFORM_DIR, capture_output=True,
        )
        subprocess.run(
            ["terraform", "state", "rm", "google_compute_firewall.allow_flask"],
            cwd=TERRAFORM_DIR, capture_output=True,
        )

    state_file = BASE_DIR / "logs" / "cloud_state.json"
    if state_file.exists():
        state_file.unlink()

    log.info("=== SCALE-IN COMPLETE ===")


def status():
    log.info("=== CURRENT TERRAFORM STATE ===")
    terraform("show")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    action = sys.argv[1]
    actions = {
        "scale-out": scale_out,
        "scale-in": scale_in,
        "status": status,
    }

    if action not in actions:
        print(f"Unknown action: {action}")
        print(f"Available: {', '.join(actions)}")
        sys.exit(1)

    actions[action]()


if __name__ == "__main__":
    main()
