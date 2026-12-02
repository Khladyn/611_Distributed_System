#!/usr/bin/env bash
# Fault-tolerance demo on the 3 CCS Cloud VMs:
#   Starts master + 2 workers, then kills worker 1 (server1) mid-processing.
#   Master detects the dropped connection, reassigns unfinished images to server2,
#   and finishes with 100/100 images and zero duplicates.
# Usage: bash deploy/demo_fault_tolerance.sh
set -euo pipefail

GW="root@103.231.240.136"

ssh -p 20301 "$GW" "cd /root/ocr && python3 master.py master_config.txt" &
MASTER_PID=$!
sleep 1

ssh -p 20302 "$GW" "cd /root/ocr && .venv/bin/python worker.py worker_config.txt" &
W1_PID=$!
ssh -p 20303 "$GW" "cd /root/ocr && .venv/bin/python worker.py worker_config.txt" &
W2_PID=$!

# Wait until workers are actively processing, then force-kill server1's worker processes
sleep 2
echo ">>> [DEMO] Killing worker processes on server1 (20302) mid-processing..."
ssh -p 20302 "$GW" "pkill -9 -f '[w]orker.py' || true"

wait "$MASTER_PID" "$W2_PID"
wait "$W1_PID" 2>/dev/null || true

scp -q -P 20301 "$GW:/root/ocr/ocr_results.csv" .
python3 evaluate.py ocr_results.csv
