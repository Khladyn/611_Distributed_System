#!/usr/bin/env bash
# Runs a complete benchmark on the CCS Cloud VMs (1 worker node vs 2 worker nodes),
# pulls run_history.csv, and computes Tn, throughput (img/s), speedup (S), and efficiency (E).
# Usage: bash deploy/run_benchmark.sh [reps]   (default: 3 reps per configuration)
set -euo pipefail

REPS="${1:-3}"
GW="root@103.231.240.136"

# Start with a clean run_history.csv on the master so only this benchmark's runs are measured
ssh -p 20301 "$GW" "rm -f /root/ocr/run_history.csv"

for n in 1 2; do
  for r in $(seq 1 "$REPS"); do
    echo "=== Benchmark: $n worker node(s), run $r/$REPS ==="
    bash deploy/run_cluster.sh "$n"
  done
done

mkdir -p benchmark_results
scp -q -P 20301 "$GW:/root/ocr/run_history.csv" benchmark_results/run_history.csv
python3 benchmark.py benchmark_results/run_history.csv
