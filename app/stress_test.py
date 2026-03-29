"""
Stress-test client: sends concurrent requests to the Flask app
to push CPU and memory usage above the 75% threshold.
"""

import argparse
import os
import sys
import threading
import time

import requests

DEFAULT_URL = "http://localhost:5000"


def cpu_stress(base_url: str, rounds: int, duration: int):
    """Hammer the /compute endpoint for `duration` seconds."""
    end = time.time() + duration
    count = 0
    while time.time() < end:
        try:
            r = requests.get(f"{base_url}/compute", params={"rounds": rounds}, timeout=120)
            count += 1
            print(f"[CPU] Request #{count} — {r.json().get('elapsed_seconds', '?')}s")
        except requests.RequestException as e:
            print(f"[CPU] Error: {e}")
    return count


def memory_stress(base_url: str, mb: int, bursts: int):
    """Hit the /allocate-memory endpoint repeatedly."""
    for i in range(bursts):
        try:
            r = requests.get(f"{base_url}/allocate-memory", params={"mb": mb}, timeout=30)
            print(f"[MEM] Burst #{i + 1} — {r.json()}")
        except requests.RequestException as e:
            print(f"[MEM] Error: {e}")
        time.sleep(0.5)


def run_parallel_cpu(base_url: str, threads: int, rounds: int, duration: int):
    """Launch multiple threads hitting the compute endpoint."""
    workers = []
    for _ in range(threads):
        t = threading.Thread(target=cpu_stress, args=(base_url, rounds, duration))
        t.start()
        workers.append(t)
    for t in workers:
        t.join()


def main():
    parser = argparse.ArgumentParser(description="Stress-test the demo application")
    parser.add_argument("--url", default=DEFAULT_URL, help="Base URL of the app")
    parser.add_argument("--threads", type=int, default=4, help="Concurrent CPU threads")
    parser.add_argument("--rounds", type=int, default=1_000_000, help="Hash rounds per request")
    parser.add_argument("--duration", type=int, default=120, help="Duration in seconds")
    parser.add_argument("--mem-bursts", type=int, default=10, help="Memory allocation bursts")
    parser.add_argument("--mem-mb", type=int, default=128, help="MB per memory burst")
    args = parser.parse_args()

    print(f"=== Stress Test ===")
    print(f"Target : {args.url}")
    print(f"CPU    : {args.threads} threads x {args.rounds} rounds for {args.duration}s")
    print(f"Memory : {args.mem_bursts} bursts x {args.mem_mb} MB")
    print()

    mem_thread = threading.Thread(
        target=memory_stress, args=(args.url, args.mem_mb, args.mem_bursts)
    )
    mem_thread.start()

    run_parallel_cpu(args.url, args.threads, args.rounds, args.duration)
    mem_thread.join()
    print("\n=== Stress test complete ===")


if __name__ == "__main__":
    main()
