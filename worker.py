# Worker node
# Spawns n_workers processes (or threads). Each worker opens its own TCP connection to the master
# and loops:
#   REQUEST -> receive TASK (image bytes) -> preprocess + OCR -> send RESULT
# until the master replies SHUTDOWN. Images are never written to disk on the worker.
#
# Usage: python worker.py [worker_config.txt] [--workers N] [--backend process|thread]

import argparse
import multiprocessing as mp
import socket
import threading
import time

from common.config import load_config
from common.protocol import REQUEST, RESULT, SHUTDOWN, TASK, recv_msg, send_msg

CONNECT_RETRIES = 30          # master may start after the workers
CONNECT_DELAY_S = 1.0


def log(print_lock, msg: str) -> None:
    with print_lock:
        print(f"{time.strftime('%H:%M:%S')} [{socket.gethostname()}] {msg}", flush=True)


def connect(host: str, port: int) -> socket.socket:
    for attempt in range(CONNECT_RETRIES):
        try:
            sock = socket.create_connection((host, port), timeout=5)
            sock.settimeout(None)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return sock
        except OSError:
            time.sleep(CONNECT_DELAY_S)
    raise ConnectionError(f"could not reach master at {host}:{port}")


def worker_loop(idx: int, host: str, port: int, counter, counter_lock, print_lock, tag: str) -> None:
    # Heavy imports happen inside the worker
    from common.preprocessing import preprocess_image
    from common.ocr_engine import extract_text

    node = socket.gethostname()
    name = f"{tag}{idx}"
    try:
        sock = connect(host, port)
    except ConnectionError as e:
        log(print_lock, f"{name}: {e}")
        return
    log(print_lock, f"{name}: connected to master {host}:{port}")

    done = 0
    try:
        with sock:
            while True:
                send_msg(sock, {"type": REQUEST, "node": node})
                header, payload = recv_msg(sock)

                if header["type"] == SHUTDOWN:
                    log(print_lock, f"{name}: received SHUTDOWN after {done} images")
                    break
                if header["type"] != TASK:
                    raise ValueError(f"unexpected message {header['type']}")

                filename = header["filename"]
                t0 = time.perf_counter()
                try:
                    text = extract_text(preprocess_image(payload))
                except Exception as e:            # bad image: still report so it appears exactly once
                    log(print_lock, f"{name}: error on {filename}: {e}")
                    text = ""
                ms = round((time.perf_counter() - t0) * 1000, 2)

                send_msg(sock, {"type": RESULT, "filename": filename, "text": text, "ms": ms})
                done += 1
                with counter_lock:                # node-wide shared counter
                    if hasattr(counter, "value"):
                        counter.value += 1
                    else:
                        counter[0] += 1
    except (OSError, ConnectionError, ValueError) as e:
        log(print_lock, f"{name}: lost connection to master: {e}")


def main() -> None:
    p = argparse.ArgumentParser(description="Distributed OCR worker node")
    p.add_argument("config", nargs="?", default="worker_config.txt")
    p.add_argument("--workers", "-w", type=int, help="Override n_workers")
    p.add_argument("--backend", "-b", choices=["process", "thread"], help="Override concurrency backend")
    args = p.parse_args()

    cfg = load_config(args.config, {
        "master_host": "127.0.0.1",
        "master_port": "5000",
        "n_workers": "2",
        "backend": "process",
    })
    host = cfg["master_host"]
    port = int(cfg["master_port"])
    n = max(1, args.workers if args.workers is not None else int(cfg["n_workers"]))
    backend = args.backend or ("thread" if "thread" in cfg.get("backend", "process").lower() else "process")

    if backend == "thread":
        counter = [0]
        counter_lock = threading.Lock()
        print_lock = threading.Lock()
        workers = [threading.Thread(target=worker_loop, args=(i + 1, host, port, counter, counter_lock, print_lock, "T"))
                   for i in range(n)]
    else:
        counter = mp.Value("i", 0)                # images processed by this node (lock-protected)
        counter_lock = counter.get_lock()
        print_lock = mp.Lock()                    # serialises console output across processes
        workers = [mp.Process(target=worker_loop, args=(i + 1, host, port, counter, counter_lock, print_lock, "P"))
                   for i in range(n)]

    log(print_lock, f"starting {n} worker {backend}(s) -> master {host}:{port}")
    for w in workers:
        w.start()
    try:
        for w in workers:
            w.join()
    except KeyboardInterrupt:
        log(print_lock, "interrupted, stopping workers")
        for w in workers:
            if hasattr(w, "terminate"):
                w.terminate()
            w.join()
    total_done = counter.value if hasattr(counter, "value") else counter[0]
    log(print_lock, f"node finished: {total_done} images processed")


if __name__ == "__main__":
    main()
