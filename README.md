# CSC611M MP2 – Distributed OCR Pipeline

Extends the MP1 parallel OCR pipeline into a **master + N worker nodes** system communicating strictly over TCP (`socket`, `threading`, `multiprocessing`, `json`, `struct`). Only the master has access to `dataset/`; workers receive image bytes in memory, run preprocessing + Tesseract OCR, and return extracted text.

## Architecture

```mermaid
flowchart LR
    subgraph M["Master node (server0 · 10.20.201.45)"]
        D[(dataset/)] --> TB["TaskBoard<br/>pending · in_progress · completed<br/>(threading.Condition)"]
        TB --> CSV[ocr_results.csv]
        H1[handler thread] --- TB
        H2[handler thread] --- TB
    end
    subgraph W1["Worker node (server1 · 10.20.201.46)"]
        P1[worker 1]
        P2[worker 2]
    end
    subgraph W2["Worker node (server2 · 10.20.201.47)"]
        P3[worker 1]
        P4[worker 2]
    end
    P1 <-->|TCP 5000| H1
    P2 <-->|TCP 5000| H1
    P3 <-->|TCP 5000| H2
    P4 <-->|TCP 5000| H2
```

| File | Role |
|---|---|
| `master.py` | Image queue (`TaskBoard`), task tracking, failure reassignment, CSV writer, shutdown |
| `worker.py` | Spawns `n_workers` processes or threads; pulls images, preprocesses, runs OCR, returns text |
| `common/protocol.py` | Length-prefixed TCP framing: `[hdr_len][payload_len][JSON header][image bytes]` |
| `common/preprocessing.py` | MP1 4-step preprocessing (grayscale → 3×3 median → 1.5× contrast → Otsu) from bytes |
| `common/ocr_engine.py` | Tesseract wrapper (`pytesseract`) with edge-noise cleanup |
| `evaluate.py` | Verifies sequential IDs, zero duplicates/missing rows, and character/word accuracy |
| `benchmark.py` | Computes $T_n$, throughput, speedup ($S = T_1/T_n$), efficiency ($E = S/n$), and plots charts |

### Key Design
- **Distribution (pull model):** Each worker opens a TCP connection (`TCP_NODELAY` + `SO_KEEPALIVE`) and loops `REQUEST → TASK(bytes) → RESULT`. Faster workers pull more tasks automatically.
- **Synchronization:** `TaskBoard` guards `pending`, `in_progress`, `completed`, `next_id`, and `ocr_results.csv` with a single `threading.Condition`. Duplicate/late results are dropped so every image is written **exactly once**. Workers protect their local node counter with a `Lock`.
- **Fault tolerance & shutdown:** If a worker disconnects or exceeds `task_timeout`, its in-progress image is requeued at the front of `pending`. Once `completed == total`, `notify_all()` wakes idle handlers to send `SHUTDOWN`.

## Setup & Running on the CCS Cloud VMs

| VM | Private IP | SSH | Role |
|---|---|---|---|
| `csc611m-04-server0` (hera) | `10.20.201.45` | `ssh -p 20301 root@103.231.240.136` | Master |
| `csc611m-04-server1` (artemis) | `10.20.201.46` | `ssh -p 20302 root@103.231.240.136` | Worker 1 |
| `csc611m-04-server2` (athena) | `10.20.201.47` | `ssh -p 20303 root@103.231.240.136` | Worker 2 |

**One-time setup:**
```bash
bash deploy/push.sh
ssh -p 20302 root@103.231.240.136 "cd /root/ocr && bash deploy/setup_worker.sh"
ssh -p 20303 root@103.231.240.136 "cd /root/ocr && bash deploy/setup_worker.sh"
```

**Quick-run scripts (from your Mac):**
```bash
bash deploy/run_cluster.sh             # Run 1 master + 2 workers, pull & validate ocr_results.csv
bash deploy/run_cluster.sh 1           # Run with 1 worker node only
bash deploy/demo_fault_tolerance.sh    # Kill server1 mid-run, verify reassignment & 100/100 output
bash deploy/run_benchmark.sh           # 3-mode benchmark (single, process, thread) + charts
```

## Test Plan
1. **Correctness (`bash deploy/run_cluster.sh`):** Verify `100/100` rows in `ocr_results.csv`, sequential IDs `1..100`, `0` duplicates/missing/unexpected files, and `94/100` exact word matches (`99.6%` character accuracy).
2. **Fault Tolerance (`bash deploy/demo_fault_tolerance.sh`):** Force-kill `worker.py` on `server1` mid-run (`pkill -9 -f '[w]orker.py'`); confirm master logs `Worker ... failed` + `Reassigning imgXXXX.png`, `server2` finishes the remaining images, and `evaluate.py` still reports `100/100` unique rows.
3. **Scaling & Concurrency (`bash deploy/run_benchmark.sh`):** Compare 1 vs 2 worker nodes across 3 worker concurrency modes (`single`: 1 process/node, `process`: 2 processes/node, `thread`: 2 threads/node), 3 runs each.

## Benchmark Results (100 Images, 3 Runs/Config)

### CCS Cloud (1 vs 2 Worker Nodes)

| Mode | Worker Nodes | Avg Time $T_n$ (s) | Throughput (img/s) | Speedup $S$ | Efficiency $E$ |
|---|---:|---:|---:|---:|---:|
| No Concurrency (`single`, 1/node) | 1 | 7.780 | 12.85 | 1.000 | 1.000 |
| No Concurrency (`single`, 1/node) | 2 | 3.981 | 25.12 | 1.954 | 0.977 |
| Multiprocessing (`process`, 2/node) | 1 | 4.134 | 24.19 | 1.000 | 1.000 |
| Multiprocessing (`process`, 2/node) | 2 | 2.139 | 46.75 | 1.933 | 0.966 |
| Multithreading (`thread`, 2/node) | 1 | 4.109 | 24.34 | 1.000 | 1.000 |
| Multithreading (`thread`, 2/node) | 2 | **2.115** | **47.27** | 1.942 | 0.971 |

- **Optimal CCS Cloud config:** `2` worker nodes with multithreading (`2/node`) at **2.115 s** (`47.27 img/s`, `1.942x` speedup, `0.971` efficiency).
- Generated CCS Cloud charts in `benchmark_results/`: `benchmark.png`, `mode_comparison.png`, `benchmark_table.png`, plus `benchmark.csv` and `mode_comparison.csv`.

### Docker Compose Scaling (1–4 Worker Containers, `n_workers=2`)

| Worker Containers | Avg Time $T_n$ (s) | Throughput (img/s) | Speedup $S$ | Efficiency $E$ |
|---:|---:|---:|---:|---:|
| 1 | 3.094 | 32.32 | 1.000 | 1.000 |
| 2 | 1.800 | 55.56 | 1.719 | 0.860 |
| 3 | **1.504** | **66.50** | **2.058** | 0.686 |
| 4 | 2.699 | 37.06 | 1.147 | 0.287 |

- **Takeaway:** `2` worker containers gives the best speedup × efficiency trade-off (`86.0%` efficiency), `3` containers is fastest (`1.504 s`), and `4` containers degrades due to CPU contention on a single host.
- Generated Docker charts in `benchmark_results/`: `docker_benchmark.png`, `docker_scaling.png`, `docker_table.png`, plus `docker_benchmark.csv` and `docker_history.csv`.
- Re-run locally (needs Docker Desktop): `python3 benchmark.py --docker 1 2 3 4 --reps 3`
