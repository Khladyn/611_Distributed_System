# Benchmark: speedup S = T1 / Tn and efficiency E = S / n over the number of worker nodes
#
# Two sources of timings:
#   python benchmark.py run_history.csv          # analyse runs logged by master.py on the VMs
#   python benchmark.py --docker 1 2 3 4 --reps 3   # run the docker-compose cluster for each n, then analyse
#
# Output: benchmark_results/benchmark.csv (+ benchmark.png if matplotlib is installed)

import argparse
import csv
import os
import subprocess
import tempfile
from collections import defaultdict
from statistics import mean

OUT_DIR = "benchmark_results"


def run_docker(nodes, reps, history_path):
    """Runs the full cluster once per (n, rep) and appends master's run_history row locally."""
    subprocess.run(["docker", "compose", "build"], check=True)
    for n in nodes:
        for r in range(reps):
            print(f"--- docker run: {n} worker node(s), rep {r + 1}/{reps}")
            subprocess.run(["docker", "compose", "up", "--scale", f"worker={n}"], check=True)
            with tempfile.TemporaryDirectory() as tmp:
                local = os.path.join(tmp, "run_history.csv")
                subprocess.run(["docker", "compose", "cp", "master:/app/run_history.csv", local], check=True)
                subprocess.run(["docker", "compose", "cp", "master:/app/ocr_results.csv", "ocr_results.csv"],
                               check=True)
                with open(local, encoding="utf-8") as f:
                    rows = list(csv.reader(f))[1:]
            new_file = not os.path.exists(history_path)
            with open(history_path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new_file:
                    w.writerow(["timestamp", "worker_nodes", "images", "total_time_s"])
                w.writerows(rows)
            subprocess.run(["docker", "compose", "down"], check=True)


def analyse(history_path):
    times = defaultdict(list)
    images = defaultdict(list)
    with open(history_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            n = int(row["worker_nodes"])
            times[n].append(float(row["total_time_s"]))
            images[n].append(int(row["images"]))
    if 1 not in times:
        raise SystemExit("Need at least one run with 1 worker node to compute T1")

    t1 = mean(times[1])
    results = []
    for n in sorted(times):
        tn = mean(times[n])
        s = t1 / tn
        avg_imgs = mean(images[n])
        results.append({
            "worker_nodes": n,
            "runs": len(times[n]),
            "avg_time_s": round(tn, 4),
            "throughput_ips": round(avg_imgs / tn, 2),
            "speedup": round(s, 3),
            "efficiency": round(s / n, 3),
        })

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "benchmark.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=results[0].keys())
        w.writeheader()
        w.writerows(results)

    print(f"\n{'nodes':>5} {'runs':>5} {'Tn (s)':>10} {'img/s':>8} {'S':>7} {'E':>7}")
    for r in results:
        print(f"{r['worker_nodes']:>5} {r['runs']:>5} {r['avg_time_s']:>10.3f} "
              f"{r['throughput_ips']:>8.2f} {r['speedup']:>7.3f} {r['efficiency']:>7.3f}")
    best = max(results, key=lambda r: r["speedup"] * r["efficiency"])
    print(f"\nBest speedup x efficiency trade-off: {best['worker_nodes']} worker node(s)")

    try:
        os.environ.setdefault("MPLCONFIGDIR", tempfile.gettempdir())
        import matplotlib.pyplot as plt
    except ImportError:
        return
    ns = [r["worker_nodes"] for r in results]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 4))
    a1.plot(ns, [r["speedup"] for r in results], "o-", label="measured")
    a1.plot(ns, ns, "--", color="gray", label="ideal")
    a1.set(title="Speedup", xlabel="worker nodes", ylabel="S = T1 / Tn", xticks=ns)
    a1.legend()
    a2.plot(ns, [r["efficiency"] for r in results], "o-", color="tab:orange")
    a2.set(title="Efficiency", xlabel="worker nodes", ylabel="E = S / n", xticks=ns, ylim=(0, 1.1))
    fig.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, "benchmark.png"), dpi=150)
    print(f"Saved {OUT_DIR}/benchmark.png")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("history", nargs="?", default=os.path.join(OUT_DIR, "run_history.csv"))
    p.add_argument("--docker", type=int, nargs="+", metavar="N", help="worker node counts to run via docker compose")
    p.add_argument("--reps", type=int, default=3)
    args = p.parse_args()

    if args.docker:
        os.makedirs(os.path.dirname(args.history) or ".", exist_ok=True)
        run_docker(args.docker, args.reps, args.history)
    analyse(args.history)


if __name__ == "__main__":
    main()
