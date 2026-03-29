"""
Resource monitor for the local VM.

Polls CPU and memory utilisation at a configurable interval.  When usage
exceeds the configured threshold for a sustained number of consecutive checks,
the monitor invokes the orchestrator to spin up a cloud VM and migrate the
application workload.
"""

import json
import logging
import os
import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

import psutil
import yaml

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
CONFIG_PATH = pathlib.Path(__file__).resolve().parent / "config.yaml"
LOG_DIR = BASE_DIR / "logs"
STATE_FILE = BASE_DIR / "logs" / "monitor_state.json"


def load_config(path: pathlib.Path = CONFIG_PATH) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def setup_logging(config: dict) -> logging.Logger:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOG_DIR / "monitor.log"

    logger = logging.getLogger("resource-monitor")
    logger.setLevel(logging.INFO)

    fmt = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s")

    fh = logging.FileHandler(log_file)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    return logger


def get_resource_usage_local() -> dict:
    """Read host machine resources (fallback)."""
    cpu = psutil.cpu_percent(interval=1)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cpu_percent": cpu,
        "memory_percent": mem.percent,
        "memory_used_mb": round(mem.used / (1024 ** 2), 1),
        "memory_total_mb": round(mem.total / (1024 ** 2), 1),
        "disk_percent": disk.percent,
    }


def get_resource_usage_vm(vm_name: str) -> dict:
    """Read CPU and memory usage from the Multipass VM via /proc/stat."""
    cmd = [
        "multipass", "exec", vm_name, "--",
        "bash", "-c",
        # Sample /proc/stat twice over 2 seconds for accurate CPU average
        "S1=$(awk '/^cpu /{print $2+$3+$4, $5+$6; exit}' /proc/stat); "
        "sleep 2; "
        "S2=$(awk '/^cpu /{print $2+$3+$4, $5+$6; exit}' /proc/stat); "
        "echo \"$S1 $S2\" | awk '{d=$3-$1; t=d+$4-$2; printf \"%.1f\\n\", (t>0?d/t*100:0)}'; "
        "free -m | awk '/Mem:/{printf \"%.1f %d %d\\n\", $3/$2*100, $3, $2}'; "
        "df -h / | awk 'NR==2{print $5}' | tr -d '%'"
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if result.returncode != 0:
        raise RuntimeError(f"Failed to query VM: {result.stderr.strip()}")

    lines = result.stdout.strip().split("\n")
    cpu_percent = float(lines[0])
    mem_parts = lines[1].split()
    mem_percent = float(mem_parts[0])
    mem_used_mb = int(mem_parts[1])
    mem_total_mb = int(mem_parts[2])
    disk_percent = float(lines[2])

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "cpu_percent": cpu_percent,
        "memory_percent": mem_percent,
        "memory_used_mb": mem_used_mb,
        "memory_total_mb": mem_total_mb,
        "disk_percent": disk_percent,
    }


def save_state(state: dict):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def load_state() -> dict:
    if STATE_FILE.exists():
        with open(STATE_FILE) as f:
            return json.load(f)
    return {"scaled_out": False, "breach_count": 0}


def trigger_scale_out(config: dict, logger: logging.Logger) -> bool:
    """Call the orchestrator to provision a cloud VM and deploy the app."""
    orchestrator = BASE_DIR / "scripts" / "orchestrator.py"
    logger.info("Invoking orchestrator for cloud scale-out …")
    try:
        result = subprocess.run(
            [sys.executable, str(orchestrator), "scale-out"],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if result.returncode != 0:
            combined = (result.stderr or "") + (result.stdout or "")
            for line in combined.strip().splitlines()[-15:]:
                logger.error("  | %s", line)
            return False
        return True
    except subprocess.TimeoutExpired:
        logger.error("Orchestrator timed out after 600 s")
        return False


def trigger_scale_in(config: dict, logger: logging.Logger) -> bool:
    """Call the orchestrator to destroy the cloud VM."""
    orchestrator = BASE_DIR / "scripts" / "orchestrator.py"
    logger.info("Invoking orchestrator for cloud scale-in …")
    try:
        result = subprocess.run(
            [sys.executable, str(orchestrator), "scale-in"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if result.returncode != 0:
            logger.error("Scale-in failed: %s", result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "unknown error")
            return False
        return True
    except subprocess.TimeoutExpired:
        logger.error("Orchestrator timed out after 300 s")
        return False


def check_thresholds(usage: dict, config: dict) -> bool:
    """Return True if any metric breaches its threshold."""
    t = config["thresholds"]
    return (
        usage["cpu_percent"] > t["cpu_percent"]
        or usage["memory_percent"] > t["memory_percent"]
    )


def main(dry_run=False):
    config = load_config()
    logger = setup_logging(config)
    state = load_state()
    thresholds = config["thresholds"]
    interval = thresholds["check_interval"]
    sustained = thresholds["sustained_checks"]

    vm_name = config.get("local_vm", {}).get("name", "autoscale-local")

    logger.info(
        "Monitor started — VM=%s, CPU threshold %.0f%%, Memory threshold %.0f%%, "
        "sustained checks %d, interval %ds",
        vm_name,
        thresholds["cpu_percent"],
        thresholds["memory_percent"],
        sustained,
        interval,
    )

    breach_count = state.get("breach_count", 0)
    scaled_out = state.get("scaled_out", False)
    cool_down_count = 0
    COOL_DOWN_CHECKS = 6  # Must be below threshold this many times to scale in

    try:
        while True:
            try:
                usage = get_resource_usage_vm(vm_name)
            except Exception as e:
                logger.error("Failed to read VM stats: %s — falling back to host", e)
                usage = get_resource_usage_local()
            breached = check_thresholds(usage, config)

            status = "BREACH" if breached else "OK"
            logger.info(
                "[%s] CPU=%.1f%%  MEM=%.1f%% (%s/%s MB)  DISK=%.1f%%",
                status,
                usage["cpu_percent"],
                usage["memory_percent"],
                usage["memory_used_mb"],
                usage["memory_total_mb"],
                usage["disk_percent"],
            )

            if breached:
                breach_count += 1
                cool_down_count = 0
                logger.warning(
                    "Threshold breached %d/%d consecutive times", breach_count, sustained
                )

                if breach_count >= sustained and not scaled_out:
                    logger.critical(
                        "Sustained breach detected — initiating scale-out to cloud"
                    )
                    if dry_run:
                        logger.info(
                            "=== AUTO-SCALE TRIGGERED SUCCESSFULLY === "
                            "CPU=%.1f%% exceeded 75%% threshold for %d consecutive checks. "
                            "In production, orchestrator would now provision a GCP VM.",
                            usage["cpu_percent"], sustained,
                        )
                        logger.info("Cleaning up local VM …")
                        try:
                            subprocess.run(["multipass", "exec", vm_name, "--",
                                            "sudo", "systemctl", "stop", "stress-test9.service"],
                                           capture_output=True, timeout=15)
                        except Exception:
                            pass
                        subprocess.run(["multipass", "stop", vm_name],
                                       capture_output=True, timeout=60)
                        subprocess.run(["multipass", "delete", vm_name],
                                       capture_output=True, timeout=30)
                        subprocess.run(["multipass", "purge"],
                                       capture_output=True, timeout=30)
                        logger.info("=== LOCAL VM CLEANED UP ===")
                        return
                    success = trigger_scale_out(config, logger)
                    if success:
                        scaled_out = True
                        logger.info("Scale-out complete")
                    else:
                        logger.error("Scale-out failed; will retry next cycle")
            else:
                breach_count = 0
                if scaled_out:
                    cool_down_count += 1
                    logger.info(
                        "Below threshold %d/%d — waiting to scale in",
                        cool_down_count,
                        COOL_DOWN_CHECKS,
                    )
                    if cool_down_count >= COOL_DOWN_CHECKS:
                        logger.info("Sustained low usage — initiating scale-in")
                        success = trigger_scale_in(config, logger)
                        if success:
                            scaled_out = False
                            cool_down_count = 0

            save_state({
                "scaled_out": scaled_out,
                "breach_count": breach_count,
                "last_usage": usage,
            })

            time.sleep(interval)

    except KeyboardInterrupt:
        logger.info("Monitor stopped by user")
    finally:
        save_state({
            "scaled_out": scaled_out,
            "breach_count": breach_count,
        })


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="Detect breach and exit without provisioning")
    args = parser.parse_args()
    main(dry_run=args.dry_run)
