"""Serve one Chip Transfer job on the private, systemd-accepted Console socket."""

import base64
import json
import os
import select
import socket
import sys
import threading
from pathlib import Path

ACTIONS = {"check", "status", "tray", "inspect", "prepare", "in", "out", "resume"}
MAX_IMAGE = 10 * 1024 * 1024


def pack_frame(frame, root):
    """Send the actual image. Never expose a bench path through a Console route."""
    path = Path(frame["path"]).resolve(strict=True)
    if not path.is_relative_to(root.resolve()) or path.suffix.lower() not in {".jpg", ".jpeg"}:
        raise ValueError("Invalid camera path.")
    with path.open("rb") as file:
        data = file.read(MAX_IMAGE + 1)
    if len(data) > MAX_IMAGE or not data.startswith(b"\xff\xd8"):
        raise ValueError("Invalid JPEG.")
    return {
        "image": base64.b64encode(data).decode("ascii"),
        "kind": frame["kind"],
        "chips": frame.get("chips", []),
    }


def serve(peer, bench, root):
    send_lock = threading.Lock()
    lost = threading.Event()

    def cancelled():
        if lost.is_set():
            return True
        # The client closes its write half on Stop or control loss.
        if select.select([peer], [], [], 0)[0]:
            lost.set()
        return lost.is_set()

    def send(kind, body):
        raw = json.dumps({kind: body}, allow_nan=False, separators=(",", ":")).encode() + b"\n"
        with send_lock:
            try:
                peer.sendall(raw)
            except OSError:
                lost.set()

    peer.settimeout(15)
    with peer.makefile("rb") as stream:
        request = json.loads(stream.readline(8193))
    action = request["action"]
    if action not in ACTIONS or cancelled():
        return
    if action == "check":
        result = bench.check()
    else:
        result = bench.run(
            action, request["payload"], lambda event: send("event", event), cancelled
        )
        if result.get("frame"):
            result["frame"] = pack_frame(result["frame"], root)
    send("result", result)


def main():
    # Protocol data uses a dedicated file descriptor. The existing tool prints to stdout.
    with socket.socket(fileno=os.dup(0)) as peer:
        os.dup2(2, 1)
        import chip_transfer_bench

        serve(peer, chip_transfer_bench, Path.cwd() / "work/chip-transfer")


if __name__ == "__main__":
    sys.exit(main())
