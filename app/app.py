"""
Sample CPU-intensive Flask application.
Serves as the workload to demonstrate local VM → cloud auto-scaling.
"""

import hashlib
import os
import time

from flask import Flask, jsonify, request

app = Flask(__name__)

INSTANCE_ID = os.environ.get("INSTANCE_ID", "local-vm")


@app.route("/")
def index():
    return jsonify({
        "service": "vm-autoscale-demo",
        "instance": INSTANCE_ID,
        "status": "healthy",
        "timestamp": time.time(),
    })


@app.route("/health")
def health():
    return jsonify({"status": "ok", "instance": INSTANCE_ID})


@app.route("/compute", methods=["GET", "POST"])
def compute():
    """
    CPU-intensive endpoint: computes repeated SHA-256 hashes.
    Query param `rounds` controls intensity (default 500_000).
    """
    rounds = int(request.args.get("rounds", 500_000))
    data = b"autoscale-benchmark"
    start = time.perf_counter()
    for _ in range(rounds):
        data = hashlib.sha256(data).digest()
    elapsed = time.perf_counter() - start
    return jsonify({
        "instance": INSTANCE_ID,
        "rounds": rounds,
        "elapsed_seconds": round(elapsed, 4),
        "hash": data.hex(),
    })


@app.route("/allocate-memory", methods=["GET", "POST"])
def allocate_memory():
    """
    Memory-intensive endpoint: allocates a block of memory.
    Query param `mb` controls size in megabytes (default 64).
    """
    mb = int(request.args.get("mb", 64))
    block = bytearray(mb * 1024 * 1024)
    return jsonify({
        "instance": INSTANCE_ID,
        "allocated_mb": mb,
        "status": "allocated",
    })


if __name__ == "__main__":
    port = int(os.environ.get("APP_PORT", 5000))
    app.run(host="0.0.0.0", port=port)
