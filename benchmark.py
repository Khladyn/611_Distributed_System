# Benchmark: speedup S = T1 / Tn, efficiency E = S / n, and throughput across worker nodes & modes
#
# Usage:
#   python benchmark.py benchmark_results/run_history.csv
#   python benchmark.py --compare single:history_single.csv process:history_process.csv thread:history_thread.csv
#   python benchmark.py --docker 1 2 3 4 --reps 3
#
# Output: benchmark_results/benchmark.csv, mode_comparison.csv, benchmark.png, mode_comparison.png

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
                subprocess.run(["docker", "compose", "cp", "master:/app/ocr_results.csv",
                                os.path.join(OUT_DIR, "docker_ocr_results.csv")], check=True)
                with open(local, encoding="utf-8") as f:
                    rows = list(csv.reader(f))[1:]
            new_file = not os.path.exists(history_path)
            with open(history_path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new_file:
                    w.writerow(["timestamp", "worker_nodes", "images", "total_time_s"])
                w.writerows(rows)
            subprocess.run(["docker", "compose", "down"], check=True)


def summarize(history_path):
    times = defaultdict(list)
    images = defaultdict(list)
    with open(history_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            n = int(row["worker_nodes"])
            times[n].append(float(row["total_time_s"]))
            images[n].append(int(row["images"]))
    if 1 not in times:
        raise SystemExit(f"Need at least one run with 1 worker node in {history_path}")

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
    return results


def analyse(history_path, quiet=False, prefix=""):
    results = summarize(history_path)
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, f"{prefix}benchmark.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=results[0].keys())
        w.writeheader()
        w.writerows(results)

    if not quiet:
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
    a1.grid(alpha=0.3)
    a1.legend()
    a2.plot(ns, [r["efficiency"] for r in results], "o-", color="tab:orange")
    a2.set(title="Efficiency", xlabel="worker nodes", ylabel="E = S / n", xticks=ns, ylim=(0, 1.15))
    a2.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT_DIR, f"{prefix}benchmark.png"), dpi=150)
    plt.close(fig)
    print(f"Saved {OUT_DIR}/{prefix}benchmark.png")

    if prefix:
        # 2. 3-panel scaling chart (Execution Time, Throughput, Speedup & Efficiency)
        x = list(range(len(results)))
        x_labels = [f"{r['worker_nodes']} Node{'s' if r['worker_nodes'] > 1 else ''}" for r in results]
        tn = [r["avg_time_s"] for r in results]
        tp = [r["throughput_ips"] for r in results]
        sp = [r["speedup"] for r in results]
        ef = [r["efficiency"] for r in results]

        fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))
        b = axes[0].bar(x, tn, width=0.55, color="tab:blue")
        axes[0].set(title="Execution Time (lower is better)", ylabel="Time (s)", xticks=x, xticklabels=x_labels)
        axes[0].bar_label(b, fmt="%.2fs", padding=2, fontsize=8.5)
        axes[0].grid(axis="y", alpha=0.3)

        b = axes[1].bar(x, tp, width=0.55, color="tab:purple")
        axes[1].set(title="Throughput (higher is better)", ylabel="Images / sec", xticks=x, xticklabels=x_labels)
        axes[1].bar_label(b, fmt="%.1f", padding=2, fontsize=8.5)
        axes[1].grid(axis="y", alpha=0.3)

        w = 0.35
        b1 = axes[2].bar([i - w / 2 for i in x], sp, w, label="Speedup (S = T1/Tn)", color="tab:green")
        b2 = axes[2].bar([i + w / 2 for i in x], ef, w, label="Efficiency (E = S/n)", color="tab:orange")
        axes[2].set(title="Scaling (Speedup & Efficiency)", ylabel="Ratio", xticks=x, xticklabels=x_labels,
                    ylim=(0, max(sp + [1.2]) * 1.18))
        axes[2].bar_label(b1, fmt="%.2fx", padding=2, fontsize=8)
        axes[2].bar_label(b2, fmt="%.2f", padding=2, fontsize=8)
        axes[2].grid(axis="y", alpha=0.3)
        axes[2].legend(fontsize=8)

        fig.tight_layout()
        scaling_png = os.path.join(OUT_DIR, f"{prefix}scaling.png")
        fig.savefig(scaling_png, dpi=150)
        plt.close(fig)
        print(f"Saved {scaling_png}")

        # 3. Tabular summary chart
        headers = ["Worker Nodes", "Runs", "Avg Time Tn (s)", "Throughput (img/s)", "Speedup (S)", "Efficiency (E)"]
        cell_text = [
            [str(r["worker_nodes"]), str(r["runs"]), f"{r['avg_time_s']:.3f}",
             f"{r['throughput_ips']:.2f}", f"{r['speedup']:.3f}x", f"{r['efficiency']:.3f}"]
            for r in results
        ]
        fig, ax = plt.subplots(figsize=(9.5, 0.75 + 0.45 * len(cell_text)))
        ax.axis("off")
        ax.set_title("Docker Container Benchmark Summary (100 Images, n_workers=2)", fontsize=12, fontweight="bold", pad=12)
        tbl = ax.table(cellText=cell_text, colLabels=headers, cellLoc="center", loc="center")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(9.5)
        tbl.scale(1, 1.5)
        for (row, col), cell in tbl.get_celld().items():
            if row == 0:
                cell.set_facecolor("#1f4e79")
                cell.set_text_props(color="white", fontweight="bold")
            elif row % 2 == 0:
                cell.set_facecolor("#f2f5f9")
            cell.set_edgecolor("#d0d7de")
        fig.tight_layout()
        table_png = os.path.join(OUT_DIR, f"{prefix}table.png")
        fig.savefig(table_png, dpi=150, bbox_inches="tight")
        plt.close(fig)
        print(f"Saved {table_png}")


def compare_modes(items):
    os.makedirs(OUT_DIR, exist_ok=True)
    all_rows = []
    by_mode = {}
    for item in items:
        mode, path = item.split(":", 1)
        res = summarize(path)
        by_mode[mode] = res
        for r in res:
            all_rows.append({"mode": mode, **r})

    out_csv = os.path.join(OUT_DIR, "mode_comparison.csv")
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=all_rows[0].keys())
        w.writeheader()
        w.writerows(all_rows)

    print(f"\n{'mode':<10} {'nodes':>5} {'runs':>5} {'Tn (s)':>8} {'img/s':>8} {'S':>7} {'E':>7}")
    for r in all_rows:
        print(f"{r['mode']:<10} {r['worker_nodes']:>5} {r['runs']:>5} {r['avg_time_s']:>8.3f} "
              f"{r['throughput_ips']:>8.2f} {r['speedup']:>7.3f} {r['efficiency']:>7.3f}")

    # Also generate standard benchmark.png from process mode if present
    if "process" in by_mode:
        analyse(dict(item.split(":", 1) for item in items)["process"], quiet=True)

    try:
        os.environ.setdefault("MPLCONFIGDIR", tempfile.gettempdir())
        import matplotlib.pyplot as plt
    except ImportError:
        return

    modes = list(by_mode.keys())
    labels = {"single": "No Concurrency\n(1 proc/node)", "process": "Multiprocessing\n(2 proc/node)",
              "thread": "Multithreading\n(2 thread/node)"}
    x_labels = [labels.get(m, m) for m in modes]
    x = list(range(len(modes)))
    w = 0.35

    t_1 = [next(r["avg_time_s"] for r in by_mode[m] if r["worker_nodes"] == 1) for m in modes]
    t_2 = [next(r["avg_time_s"] for r in by_mode[m] if r["worker_nodes"] == 2) for m in modes]
    tp_1 = [next(r["throughput_ips"] for r in by_mode[m] if r["worker_nodes"] == 1) for m in modes]
    tp_2 = [next(r["throughput_ips"] for r in by_mode[m] if r["worker_nodes"] == 2) for m in modes]
    s_2 = [next(r["speedup"] for r in by_mode[m] if r["worker_nodes"] == 2) for m in modes]
    e_2 = [next(r["efficiency"] for r in by_mode[m] if r["worker_nodes"] == 2) for m in modes]

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5))

    # 1. Execution Time
    b1 = axes[0].bar([i - w / 2 for i in x], t_1, w, label="1 Worker Node")
    b2 = axes[0].bar([i + w / 2 for i in x], t_2, w, label="2 Worker Nodes")
    axes[0].set(title="Execution Time (lower is better)", ylabel="Time (s)", xticks=x, xticklabels=x_labels)
    axes[0].bar_label(b1, fmt="%.2fs", padding=2, fontsize=8)
    axes[0].bar_label(b2, fmt="%.2fs", padding=2, fontsize=8)
    axes[0].grid(axis="y", alpha=0.3)
    axes[0].legend()

    # 2. Throughput
    b1 = axes[1].bar([i - w / 2 for i in x], tp_1, w, label="1 Worker Node")
    b2 = axes[1].bar([i + w / 2 for i in x], tp_2, w, label="2 Worker Nodes")
    axes[1].set(title="Throughput (higher is better)", ylabel="Images / sec", xticks=x, xticklabels=x_labels)
    axes[1].bar_label(b1, fmt="%.1f", padding=2, fontsize=8)
    axes[1].bar_label(b2, fmt="%.1f", padding=2, fontsize=8)
    axes[1].grid(axis="y", alpha=0.3)
    axes[1].legend()

    # 3. Speedup & Efficiency (2 nodes vs 1 node)
    b1 = axes[2].bar([i - w / 2 for i in x], s_2, w, label="Speedup (S = T1/T2)", color="tab:green")
    b2 = axes[2].bar([i + w / 2 for i in x], e_2, w, label="Efficiency (E = S/2)", color="tab:orange")
    axes[2].axhline(2.0, linestyle="--", color="gray", alpha=0.6, label="Ideal Speedup (2.0)")
    axes[2].set(title="2-Node Scaling (Speedup & Efficiency)", ylabel="Ratio", xticks=x, xticklabels=x_labels,
                ylim=(0, max(s_2 + [2.2]) * 1.15))
    axes[2].bar_label(b1, fmt="%.2fx", padding=2, fontsize=8)
    axes[2].bar_label(b2, fmt="%.2f", padding=2, fontsize=8)
    axes[2].grid(axis="y", alpha=0.3)
    axes[2].legend(fontsize=8)

    fig.tight_layout()
    out_png = os.path.join(OUT_DIR, "mode_comparison.png")
    fig.savefig(out_png, dpi=150)
    plt.close(fig)
    print(f"Saved {out_png}")

    # 4. Tabular graph of all benchmark results
    mode_names = {"single": "No Concurrency (1/node)", "process": "Multiprocessing (2/node)",
                  "thread": "Multithreading (2/node)"}
    headers = ["Mode", "Worker Nodes", "Runs", "Avg Time Tn (s)", "Throughput (img/s)", "Speedup (S)", "Efficiency (E)"]
    cell_text = [
        [mode_names.get(r["mode"], r["mode"]), str(r["worker_nodes"]), str(r["runs"]),
         f"{r['avg_time_s']:.3f}", f"{r['throughput_ips']:.2f}", f"{r['speedup']:.3f}x", f"{r['efficiency']:.3f}"]
        for r in all_rows
    ]
    fig, ax = plt.subplots(figsize=(11, 0.75 + 0.45 * len(cell_text)))
    ax.axis("off")
    ax.set_title("Distributed OCR Benchmark Summary (100 Images)", fontsize=12, fontweight="bold", pad=12)
    col_widths = [0.27, 0.12, 0.07, 0.14, 0.16, 0.12, 0.12]
    tbl = ax.table(cellText=cell_text, colLabels=headers, colWidths=col_widths, cellLoc="center", loc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9.5)
    tbl.scale(1, 1.5)
    for (row, col), cell in tbl.get_celld().items():
        if row == 0:
            cell.set_facecolor("#1f4e79")
            cell.set_text_props(color="white", fontweight="bold")
        elif row % 2 == 0:
            cell.set_facecolor("#f2f5f9")
        cell.set_edgecolor("#d0d7de")
    fig.tight_layout()
    table_png = os.path.join(OUT_DIR, "benchmark_table.png")
    fig.savefig(table_png, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {table_png}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("history", nargs="?", default=os.path.join(OUT_DIR, "run_history.csv"))
    p.add_argument("--docker", type=int, nargs="+", metavar="N", help="worker node counts to run via docker compose")
    p.add_argument("--reps", type=int, default=3)
    p.add_argument("--compare", nargs="+", metavar="MODE:CSV", help="compare multiple mode history CSVs")
    p.add_argument("--prefix", default="", help="output filename prefix (e.g. docker_)")
    args = p.parse_args()

    if args.compare:
        compare_modes(args.compare)
        return
    if args.docker:
        docker_hist = os.path.join(OUT_DIR, "docker_history.csv")
        os.makedirs(OUT_DIR, exist_ok=True)
        if os.path.exists(docker_hist):
            os.remove(docker_hist)
        run_docker(args.docker, args.reps, docker_hist)
        analyse(docker_hist, prefix="docker_")
        return
    analyse(args.history, prefix=args.prefix)


if __name__ == "__main__":
    main()
