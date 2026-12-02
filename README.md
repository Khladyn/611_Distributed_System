# CSC611M MP2 – Distributed OCR Pipeline

Extends the MP1 parallel OCR pipeline into a **master + N worker nodes** system that communicates
only over TCP. Built with the Python standard library (`socket`, `threading`, `multiprocessing`, `json`, `struct`) plus
Pillow/NumPy/pytesseract for OCR on the workers.

## Architecture

```mermaid
flowchart LR
    subgraph M["Master node (server0 · 10.20.201.45)"]
        D[(dataset/)] --> TB["TaskBoard<br/>pending · in_progress · completed<br/>(one Condition lock)"]
        TB --> CSV[ocr_results.csv]
        H1[handler thread] --- TB
        H2[handler thread] --- TB
        H3[handler thread] --- TB
        H4[handler thread] --- TB
    end
    subgraph W1["Worker node (server1)"]
        P1[process 1]
        P2[process 2]
    end
    subgraph W2["Worker node (server2)"]
        P3[process 3]
        P4[process 4]
    end
    P1 <-->|TCP| H1
    P2 <-->|TCP| H2
    P3 <-->|TCP| H3
    P4 <-->|TCP| H4
```

| File | Role |
|---|---|
| `master.py` | Image queue, task tracking, failure detection/reassignment, CSV writer, shutdown |
| `worker.py` | Spawns `n_workers` processes; each pulls an image, preprocesses, OCRs, returns the text |
| `common/protocol.py` | Length-prefixed framing: `[hdr_len][payload_len][JSON header][image bytes]` |
| `common/preprocessing.py` | MP1 4-step preprocessing (grayscale → median → contrast → Otsu), now from bytes |
| `common/ocr_engine.py` | MP1 Tesseract wrapper |
| `evaluate.py` | Checks exactly-once output + character accuracy vs `dataset/labels.txt` |
| `benchmark.py` | Speedup `S = T1/Tn`, efficiency `E = S/n` (from VM runs or docker-compose) |

### Distribution (pull model)
Each worker **process** opens its own TCP connection and loops `REQUEST → TASK(image bytes) → RESULT`.
Each connection gets one handler thread on the master. Faster workers ask for work more often, so the load
balances itself. Images are only ever on the master's disk; workers get raw bytes in memory.

### Synchronization
* **Master**: `TaskBoard` holds `pending` (deque), `in_progress` (dict file→worker), `completed` (set), the
  CSV writer and the ID counter. All of it is guarded by **one `threading.Condition`**:
  * `acquire()` waits while the queue is empty but images are still in flight, because one could be requeued.
  * `complete()` writes the CSV row and assigns the sequential ID under the same lock. Results for an image
    that's already completed are dropped, so **each image is written exactly once**.
  * When the last image completes, `notify_all()` wakes idle handlers so they send `SHUTDOWN`.
* **Worker node**: a `multiprocessing.Value` counter (with its own lock) for images done on the node, and a
  `multiprocessing.Lock` for console output. Processes don't share any task state, since each one has its own socket.

### Fault tolerance
A worker counts as failed when its connection **closes or resets** (process killed, VM stopped), or when it
sends no result within `task_timeout` seconds (hung or unreachable; TCP keepalive is also on). The handler's
`finally` block calls `requeue()`, which puts the image back at the **front** of the queue for the next worker.

### Shutdown
Once `completed == total`, every handler replies `SHUTDOWN` to its worker's next `REQUEST`. Workers exit their
loop, worker nodes join their processes, and the master joins its handlers, prints a summary, appends a row to
`run_history.csv` and exits.

## Configuration
`master_config.txt`
```
image_dir=dataset
port=5000
# optional: output_file=ocr_results.csv  task_timeout=60  run_history=run_history.csv
```
`worker_config.txt`
```
master_host=10.20.201.45
master_port=5000
n_workers=2
```

## Running on the CCS Cloud VMs
| VM | Private IP | SSH | Role |
|---|---|---|---|
| csc611m-04-server0 (hera) | 10.20.201.45 | `ssh -p 20301 root@103.231.240.136` | master |
| csc611m-04-server1 (artemis) | 10.20.201.46 | `ssh -p 20302 root@103.231.240.136` | worker |
| csc611m-04-server2 (athena) | 10.20.201.47 | `ssh -p 20303 root@103.231.240.136` | worker |

```bash
# 1. From your laptop: copy code (dataset goes to the master only)
bash deploy/push.sh

# 2. On each worker VM (once)
cd /root/ocr && bash deploy/setup_worker.sh

# 3. On the master VM (needs only python3)
cd /root/ocr && python3 master.py master_config.txt

# 4. On each worker VM
cd /root/ocr && .venv/bin/python worker.py worker_config.txt

# 5. Copy results back to your laptop
scp -P 20301 root@103.231.240.136:/root/ocr/ocr_results.csv .
scp -P 20301 root@103.231.240.136:/root/ocr/run_history.csv benchmark_results/
python3 evaluate.py ocr_results.csv
```

### Quick-run scripts (from your Mac)
Once `push.sh` and `setup_worker.sh` have been run:

```bash
# Run the full cluster (1 master + 2 workers), pull ocr_results.csv, and validate
bash deploy/run_cluster.sh

# Run with 1 worker node only
bash deploy/run_cluster.sh 1

# Fault-tolerance demo (kills server1 mid-run, reassigns to server2, validates)
bash deploy/demo_fault_tolerance.sh

# Complete VM benchmark (3 reps each of single-process, multiprocessing, multithreading)
# Generates benchmark_results/benchmark.csv, mode_comparison.csv, benchmark.png, mode_comparison.png
bash deploy/run_benchmark.sh
```

### Fault-tolerance demo (manual)
Start everything, and while it's running press `Ctrl+C` on one worker VM (or run `pkill -9 -f '[w]orker.py'`).
The master logs `Worker ... failed` and then `Reassigning imgXXXX.png ...`. The run still ends with 100/100 images
and `evaluate.py` reports no duplicates or missing images.

### Benchmark
`bash deploy/run_benchmark.sh` automates 1-worker vs 2-worker runs on the VMs across all three worker concurrency modes (`single` 1 process/node, `process` 2 processes/node, `thread` 2 threads/node) and writes `benchmark_results/benchmark.csv`, `mode_comparison.csv`, `benchmark.png`, and `mode_comparison.png`.
To re-analyse an existing `run_history.csv`:
```bash
python3 benchmark.py benchmark_results/run_history.csv
```
To test more node counts, run the same code locally as containers (needs Docker Desktop). The dataset is baked into the
master image only, and no volumes are shared:
```bash
python3 benchmark.py --docker 1 2 3 4 --reps 3
```
