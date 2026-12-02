# Master node
# - The only node with access to the images
# - Hosts the image queue; worker processes connect over TCP and pull tasks one at a time
# - Tracks every image as pending / in progress / completed
# - Reassigns the in-progress image of any worker whose connection drops or times out
# - Writes each result exactly once to ocr_results.csv, then signals all workers to shut down
#
# Usage: python master.py [master_config.txt]

import csv
import logging
import os
import socket
import sys
import threading
import time
from collections import Counter, deque
from typing import Optional

from common.config import load_config
from common.protocol import REQUEST, RESULT, SHUTDOWN, TASK, recv_msg, send_msg

VALID_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"}
CSV_HEADER = ["ID", "image_filename", "extracted_text", "processing_time_ms"]

logging.basicConfig(level=logging.INFO, format="%(asctime)s [master] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger()


class TaskBoard:
    """Shared state of the master. Every access goes through one Condition (mutex + wait/notify)."""

    def __init__(self, filenames, output_file: str):
        self.pending = deque(filenames)   # waiting to be assigned
        self.in_progress = {}             # filename -> worker id currently holding it
        self.completed = set()            # filenames already written to the CSV
        self.total = len(filenames)
        self.cond = threading.Condition()

        self.next_id = 1
        self.per_node = Counter()         # images completed per worker node
        self.t_start: Optional[float] = None
        self.t_end: Optional[float] = None

        self.csv_file = open(output_file, "w", newline="", encoding="utf-8")
        self.csv = csv.writer(self.csv_file)
        self.csv.writerow(CSV_HEADER)

    @property
    def done(self) -> bool:
        return len(self.completed) >= self.total

    def acquire(self, worker: str) -> Optional[str]:
        """Blocks until an image is available. Returns None once everything is completed."""
        with self.cond:
            # Queue may be empty while images are still in flight; one of them might be requeued
            while not self.pending and not self.done:
                self.cond.wait()
            if self.done:
                return None
            filename = self.pending.popleft()
            self.in_progress[filename] = worker
            if self.t_start is None:
                self.t_start = time.perf_counter()
            return filename

    def complete(self, filename: str, worker: str, node: str, text: str, ms: float) -> bool:
        """Records a result exactly once. Late duplicates (after a reassignment) are dropped."""
        with self.cond:
            if filename in self.completed:
                return False
            self.in_progress.pop(filename, None)
            if filename in self.pending:          # was requeued but the original result arrived first
                self.pending.remove(filename)
            self.completed.add(filename)

            self.csv.writerow([self.next_id, filename, text, ms])
            self.csv_file.flush()
            self.next_id += 1
            self.per_node[node] += 1

            if self.done:
                self.t_end = time.perf_counter()
                self.cond.notify_all()            # wake idle handlers so they send SHUTDOWN
            return True

    def requeue(self, filename: str, worker: str) -> None:
        """Puts a failed worker's image back at the front of the queue."""
        with self.cond:
            if self.in_progress.get(filename) == worker and filename not in self.completed:
                del self.in_progress[filename]
                self.pending.appendleft(filename)
                self.cond.notify()

    def close(self) -> None:
        self.csv_file.close()


def handle_worker(conn: socket.socket, addr, board: TaskBoard, image_dir: str, task_timeout: float) -> None:
    """One thread per worker process connection."""
    worker = f"{addr[0]}:{addr[1]}"
    node = addr[0]
    current: Optional[str] = None
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    try:
        while True:
            conn.settimeout(None)                 # idle worker holds no task, may wait freely
            header, _ = recv_msg(conn)
            if header.get("type") != REQUEST:
                raise ValueError(f"unexpected message {header.get('type')}")
            node = header.get("node", node)

            current = board.acquire(worker)
            if current is None:
                send_msg(conn, {"type": SHUTDOWN})
                log.info("Sent SHUTDOWN to %s (%s)", worker, node)
                return

            with open(os.path.join(image_dir, current), "rb") as f:
                send_msg(conn, {"type": TASK, "filename": current}, f.read())

            conn.settimeout(task_timeout)         # a hung or unreachable worker counts as failed
            header, _ = recv_msg(conn)
            if header.get("type") != RESULT or header.get("filename") != current:
                raise ValueError("unexpected or mismatched RESULT")

            board.complete(current, worker, node, header.get("text", ""), header.get("ms", 0.0))
            current = None

    except (OSError, ConnectionError, ValueError) as e:  # socket.timeout is an OSError
        log.warning("Worker %s (%s) failed: %s", worker, node, e)
    finally:
        if current is not None:
            log.warning("Reassigning %s from failed worker %s", current, worker)
            board.requeue(current, worker)
        conn.close()


def append_run_history(path: str, board: TaskBoard, total_time: float) -> None:
    new_file = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["timestamp", "worker_nodes", "images", "total_time_s"])
        w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), len(board.per_node), board.total, round(total_time, 4)])


def main() -> None:
    cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "master_config.txt", {
        "image_dir": "dataset",
        "port": "5000",
        "output_file": "ocr_results.csv",
        "task_timeout": "60",
        "run_history": "run_history.csv",
    })
    image_dir, port = cfg["image_dir"], int(cfg["port"])

    # Skip hidden files (e.g. macOS "._img0001.png" metadata created when copying from a Mac)
    files = sorted(f for f in os.listdir(image_dir)
                   if not f.startswith(".") and os.path.splitext(f)[1].lower() in VALID_EXTENSIONS)
    if not files:
        sys.exit(f"No images found in {image_dir}")

    board = TaskBoard(files, cfg["output_file"])
    threads = []

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("0.0.0.0", port))
    server.listen()
    server.settimeout(1.0)                        # lets the accept loop notice completion
    log.info("Listening on port %d with %d images from '%s'", port, len(files), image_dir)

    try:
        while not board.done:
            try:
                conn, addr = server.accept()
            except socket.timeout:
                continue
            log.info("Worker connected from %s:%d", *addr)
            t = threading.Thread(target=handle_worker, daemon=True,
                                 args=(conn, addr, board, image_dir, float(cfg["task_timeout"])))
            t.start()
            threads.append(t)
    except KeyboardInterrupt:
        log.warning("Interrupted; %d/%d images completed", len(board.completed), board.total)
        board.close()
        sys.exit(1)
    finally:
        server.close()

    # Every connected worker receives SHUTDOWN on its next REQUEST; wait for those handlers to exit
    for t in threads:
        t.join(timeout=float(cfg["task_timeout"]))
    board.close()

    total_time = board.t_end - board.t_start
    append_run_history(cfg["run_history"], board, total_time)

    print("=" * 55)
    print("DISTRIBUTED OCR PIPELINE - SUMMARY")
    print(f"  Images processed : {len(board.completed)} / {board.total}")
    print(f"  Worker nodes     : {len(board.per_node)}")
    for node, n in sorted(board.per_node.items()):
        print(f"    {node:<20} {n} images")
    print(f"  Total time       : {total_time:.4f} s")
    print(f"  Throughput       : {board.total / total_time:.2f} images/s")
    print(f"  Output file      : {cfg['output_file']}")
    print("=" * 55)


if __name__ == "__main__":
    main()
