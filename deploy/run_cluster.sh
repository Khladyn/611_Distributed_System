#!/usr/bin/env bash
# Runs the distributed OCR pipeline across the 3 CCS Cloud VMs, pulls ocr_results.csv, and validates it.
# Usage:
#   bash deploy/run_cluster.sh                            # 1 master + 2 workers (default)
#   bash deploy/run_cluster.sh 1                          # 1 master + 1 worker (for T1 benchmark)
#   bash deploy/run_cluster.sh 2 --workers 2 --backend thread
#   bash deploy/run_cluster.sh --backend thread           # defaults to 2 worker nodes
set -euo pipefail

if [[ "${1:-}" =~ ^[0-9]+$ ]]; then
  N_NODES="$1"
  shift
else
  N_NODES=2
fi
WORKER_ARGS="$*"
GW="root@103.231.240.136"

ssh -p 20301 "$GW" "cd /root/ocr && python3 master.py master_config.txt" &
PIDS=($!)
sleep 1

ssh -p 20302 "$GW" "cd /root/ocr && .venv/bin/python worker.py worker_config.txt $WORKER_ARGS" &
PIDS+=($!)

if [ "$N_NODES" -ge 2 ]; then
  ssh -p 20303 "$GW" "cd /root/ocr && .venv/bin/python worker.py worker_config.txt $WORKER_ARGS" &
  PIDS+=($!)
fi

wait "${PIDS[@]}"

scp -q -P 20301 "$GW:/root/ocr/ocr_results.csv" .
python3 evaluate.py ocr_results.csv
