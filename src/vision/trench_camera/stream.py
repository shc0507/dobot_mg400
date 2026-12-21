"""Trench camera frames from the go2rtc MJPEG stream, and the camera's V4L2 controls.

go2rtc owns the capture. Stream keeps 1 HTTP consumer of the camera4 stream open for a whole
transfer and keeps the newest JPEG; capture() returns the first frame that arrives after the
settle time. set_controls() writes V4L2 controls (exposure, gain, white balance, low-light
compensation) on the device node without opening a capture.
"""

import fcntl
import struct
import threading
import time
import urllib.request

import cv2
import numpy as np


class StreamError(RuntimeError):
    """The camera stream does not start, stops, or sends a frame that does not decode."""


def split_jpegs(buffer):
    """Complete JPEGs in buffer and the rest that may start the next one."""
    frames = []
    while True:
        start = buffer.find(b"\xff\xd8")
        end = buffer.find(b"\xff\xd9", start + 2) if start >= 0 else -1
        if start < 0 or end < 0:
            if start > 0:
                buffer = buffer[start:]
            return frames, buffer
        frames.append(buffer[start : end + 2])
        buffer = buffer[end + 2 :]


class Stream:
    """1 continuous consumer of an MJPEG URL. opener(url, timeout) returns a file-like response."""

    def __init__(self, url, *, opener=None, open_timeout=15.0, attempts=3, clock=time.time):
        self.url, self.open_timeout, self.attempts = url, float(open_timeout), int(attempts)
        self.opener = opener or (lambda u, timeout: urllib.request.urlopen(u, timeout=timeout))
        self.clock = clock
        self._cond = threading.Condition()
        self._frame = None
        self._response = None
        self._reader = None
        self._error = None

    def _read(self, response):
        buffer = b""
        try:
            while True:
                chunk = (
                    response.read1(1 << 20)
                    if hasattr(response, "read1")
                    else response.read(1 << 16)
                )
                if not chunk:
                    break
                buffer += chunk
                frames, buffer = split_jpegs(buffer)
                if frames:
                    with self._cond:
                        self._frame = (self.clock(), frames[-1])
                        self._cond.notify_all()
        except (OSError, ValueError) as error:
            self._error = str(error)
        finally:
            with self._cond:
                self._error = self._error or "stream ended"
                self._cond.notify_all()

    def open(self):
        last = None
        for attempt in range(self.attempts):
            self._frame, self._error = None, None
            try:
                self._response = self.opener(self.url, self.open_timeout)
            except OSError as error:
                last = str(error)
                time.sleep(1.0 + attempt)
                continue
            self._reader = threading.Thread(target=self._read, args=(self._response,), daemon=True)
            self._reader.start()
            with self._cond:
                self._cond.wait_for(
                    lambda: self._frame is not None or self._error, timeout=self.open_timeout
                )
                if self._frame is not None:
                    return
                last = self._error or "no frame"
            self.close()
            time.sleep(1.0 + attempt)
        raise StreamError(f"camera stream does not start: {last}")

    def close(self):
        response, self._response = self._response, None
        if response is not None:
            try:
                response.close()
            except OSError:
                pass
        if self._reader is not None:
            self._reader.join(timeout=5)
            self._reader = None

    def latest(self, after, timeout):
        """JPEG bytes of the first frame that arrived after the time `after`."""
        deadline = self.clock() + timeout
        with self._cond:
            while not (self._frame and self._frame[0] > after):
                left = deadline - self.clock()
                if left <= 0 or self._error:
                    raise StreamError(f"camera stream stopped: {self._error or 'timeout'}")
                self._cond.wait(timeout=min(left, 1.0))
            return self._frame[1]


def decode(data, size):
    """BGR frame of JPEG bytes, scaled to size (width, height) when it is smaller."""
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        raise StreamError("camera frame does not decode")
    if (im.shape[1], im.shape[0]) != tuple(size):
        im = cv2.resize(im, tuple(size), interpolation=cv2.INTER_CUBIC)
    return im


# ---------------------------------------------------------------- V4L2 controls
def _iowr(nr, size):
    return (3 << 30) | (size << 16) | (ord("V") << 8) | nr


QUERYCTRL = _iowr(36, 68)
G_CTRL = _iowr(27, 8)
S_CTRL = _iowr(28, 8)
NEXT_CTRL = 0x80000000
CTRL_CLASS = 6


def slug(name):
    """V4L2 control name in v4l2-ctl form: 'Exposure Time, Absolute' -> exposure_time_absolute."""
    s = "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_")
    while "__" in s:
        s = s.replace("__", "_")
    return s


def control_ids(fd, ioctl=fcntl.ioctl):
    """{slug: control id} of the device."""
    ids, cid = {}, NEXT_CTRL
    while True:
        buf = bytearray(struct.pack("II32siiiiI8x", cid, 0, b"", 0, 0, 0, 0, 0))
        try:
            ioctl(fd, QUERYCTRL, buf)
        except OSError:
            return ids
        found, kind, name = struct.unpack("II32siiiiI8x", buf)[:3]
        cid = found | NEXT_CTRL
        if kind != CTRL_CLASS:
            ids[slug(name.rstrip(b"\0").decode())] = found


def set_controls(device, controls, *, ioctl=fcntl.ioctl, opener=open):
    """Set [(name, value)] in order; return {name: value read back}. KeyError: unknown name."""
    if not controls:
        return {}
    with opener(device, "rb", buffering=0) as handle:
        fd = handle.fileno()
        ids = control_ids(fd, ioctl)
        missing = [name for name, _ in controls if name not in ids]
        if missing:
            raise KeyError(f"camera has no control {missing}")
        out = {}
        for name, value in controls:
            ioctl(fd, S_CTRL, bytearray(struct.pack("Ii", ids[name], int(value))))
            buf = bytearray(struct.pack("Ii", ids[name], 0))
            ioctl(fd, G_CTRL, buf)
            out[name] = struct.unpack("Ii", buf)[1]
        return out
