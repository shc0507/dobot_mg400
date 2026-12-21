"""Client for the local Chip Transfer worker. One connection per action, no retries."""

import base64
import json
import socket
import threading
from pathlib import Path


class ChipBridge:
    def __init__(self, path):
        self.path = path

    def available(self):
        return bool(self.path and Path(self.path).is_socket())

    def run(self, action, payload, emit, cancelled):
        if not self.available():
            raise OSError("Chip Transfer is not configured.")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(15)
            sock.connect(self.path)
            request = json.dumps({"action": action, "payload": payload}, allow_nan=False)
            if cancelled():
                return {"status": "stopped", "code": "CANCELLED", "message": "Cancelled."}
            sock.sendall(request.encode() + b"\n")
            done = threading.Event()

            def monitor():
                while not done.wait(0.05):
                    if cancelled():
                        try:
                            sock.shutdown(socket.SHUT_WR)
                        except OSError:
                            pass
                        return

            threading.Thread(target=monitor, daemon=True).start()
            try:
                # Some existing tool phases can take a full native stage timeout.
                sock.settimeout(210)
                with sock.makefile("rb") as stream:
                    while line := stream.readline(16 * 1024 * 1024):
                        value = json.loads(line)
                        if "event" in value:
                            emit(value["event"])
                            continue
                        result = value["result"]
                        frame = result.get("frame")
                        if frame:
                            frame["image"] = base64.b64decode(frame["image"], validate=True)
                        return result
                raise OSError("Transfer worker disconnected.")
            finally:
                done.set()
