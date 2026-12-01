# Wire protocol between master and workers (stdlib sockets only)
#
# Every message is one frame:
#   [4 bytes header_len][4 bytes payload_len][JSON header][raw payload bytes]
# The JSON header carries the message type and metadata; the payload carries image bytes.
#
# Message types:
#   worker -> master : REQUEST                         (ask for next image)
#                      RESULT  {filename, text, ms}    (OCR output for an image)
#   master -> worker : TASK    {filename} + image bytes
#                      SHUTDOWN                        (all images done, exit cleanly)

import json
import socket
import struct
from typing import Tuple

REQUEST = "REQUEST"
RESULT = "RESULT"
TASK = "TASK"
SHUTDOWN = "SHUTDOWN"

_PREFIX = struct.Struct("!II")


def send_msg(sock: socket.socket, header: dict, payload: bytes = b"") -> None:
    head = json.dumps(header).encode("utf-8")
    sock.sendall(_PREFIX.pack(len(head), len(payload)) + head + payload)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(n - len(buf), 1 << 16))
        if not chunk:
            raise ConnectionError("peer closed connection")
        buf.extend(chunk)
    return bytes(buf)


def recv_msg(sock: socket.socket) -> Tuple[dict, bytes]:
    head_len, payload_len = _PREFIX.unpack(_recv_exact(sock, _PREFIX.size))
    header = json.loads(_recv_exact(sock, head_len).decode("utf-8"))
    payload = _recv_exact(sock, payload_len) if payload_len else b""
    return header, payload
