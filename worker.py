# Worker node
# Spawns n_workers processes. Each process opens its own TCP connection to the master and loops:
#   REQUEST -> receive TASK (image bytes) -> preprocess + OCR -> send RESULT
# until the master replies SHUTDOWN. Images are never written to disk on the worker.
#
# Usage: python worker.py [worker_config.txt]

import multiprocessing as mp
import socket
import sys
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
            return sock
        except OSError:
            time.sleep(CONNECT_DELAY_S)
    raise ConnectionError(f"could not reach master at {host}:{port}")


def worker_process(idx: int, host: str, port: int, counter, print_lock) -> None:
    # Heavy imports happen inside the child process only
    from common.preprocessing import preprocess_image
    from common.ocr_engine import extract_text

    node = socket.gethostname()
    name = f"P{idx}"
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
                with counter.get_lock():          # node-wide shared counter
                    counter.value += 1
    except (OSError, ConnectionError, ValueError) as e:
        log(print_lock, f"{name}: lost connection to master: {e}")


def main() -> None:
    cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "worker_config.txt", {
        "master_host": "127.0.0.1",
        "master_port": "5000",
        "n_workers": "2",
    })
    host, port, n = cfg["master_host"], int(cfg["master_port"]), max(1, int(cfg["n_workers"]))

    counter = mp.Value("i", 0)                    # images processed by this node (lock-protected)
    print_lock = mp.Lock()                        # serialises console output across processes

    procs = [mp.Process(target=worker_process, args=(i + 1, host, port, counter, print_lock))
             for i in range(n)]
    log(print_lock, f"starting {n} worker process(es) -> master {host}:{port}")
    for p in procs:
        p.start()
    try:
        for p in procs:
            p.join()
    except KeyboardInterrupt:
        log(print_lock, "interrupted, stopping worker processes")
        for p in procs:
            p.terminate()
            p.join()
    log(print_lock, f"node finished: {counter.value} images processed")


if __name__ == "__main__":
    main()
