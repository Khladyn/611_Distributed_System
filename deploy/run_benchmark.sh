#!/usr/bin/env bash
# Runs a complete benchmark on the CCS Cloud VMs across 3 worker concurrency modes:
#   1. single  : 1 worker process per node (no intra-node concurrency)
#   2. process : 2 worker processes per node (multiprocessing)
#   3. thread  : 2 worker threads per node (multithreading)
# For each mode, runs 1 worker node vs 2 worker nodes, pulls run_history.csv,
# and generates summary CSVs + charts in benchmark_results/.
#
# Usage: bash deploy/run_benchmark.sh [reps]   (default: 3 reps per configuration)
set -euo pipefail

REPS="${1:-3}"
GW="root@103.231.240.136"
mkdir -p benchmark_results

run_mode() {
  local mode="$1"
  local w="$2"
  local backend="$3"

  ssh -p 20301 "$GW" "rm -f /root/ocr/run_history.csv"
  for n in 1 2; do
    for r in $(seq 1 "$REPS"); do
      echo "=== [$mode] $n worker node(s), run $r/$REPS ==="
      bash deploy/run_cluster.sh "$n" --workers "$w" --backend "$backend"
    done
  done
  scp -q -P 20301 "$GW:/root/ocr/run_history.csv" "benchmark_results/history_${mode}.csv"
}

run_mode "single"  1 "process"
run_mode "process" 2 "process"
run_mode "thread"  2 "thread"

# Keep default run_history.csv pointing to multiprocessing (default config)
cp benchmark_results/history_process.csv benchmark_results/run_history.csv

.venv/bin/python benchmark.py --compare \
  single:benchmark_results/history_single.csv \
  process:benchmark_results/history_process.csv \
  thread:benchmark_results/history_thread.csv
