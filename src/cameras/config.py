"""Shared, standard-library-only camera stream settings; no device or file access.

The AC410 cameras and the wrist camera send MJPEG. The crucible camera, an Arducam B0497,
sends only YUYV: ffmpeg encodes its frames to MJPEG for go2rtc.
"""

import re
from dataclasses import dataclass

# Public numbers also identify the slots in the host's comma-separated lists.
# The retired third slot can be blank or contain legacy settings. Never renumber
# Crucible (4) or Wrist (5) when omitting it.
ACTIVE_CAMERA_NUMBERS = (1, 2, 4, 5)
MJPEG_MODES = frozenset(
    {
        (1920, 1080, 60),
        (1920, 1080, 30),
        (4000, 3000, 15),
        (3840, 2160, 30),
        (2592, 1944, 30),
        (2560, 1440, 30),
        (2048, 1536, 30),
        (1600, 1200, 30),
        (1280, 720, 30),
        (1024, 768, 30),
        (1024, 576, 30),
        (800, 600, 30),
        (640, 480, 30),
        (640, 360, 30),
        (320, 240, 30),
    }
)
# The YUYV modes of the Arducam B0497 on USB 3. On USB 2 it offers only 1280x720 at 10 fps.
YUYV_MODES = frozenset(
    {
        (3840, 2160, 15),
        (3840, 2160, 10),
        (3840, 2160, 5),
        (1920, 1080, 60),
        (1920, 1080, 30),
        (1920, 1080, 15),
        (1280, 720, 90),
        (1280, 720, 60),
        (1280, 720, 30),
        (1280, 720, 15),
        (1280, 720, 10),
    }
)
# A by-path name follows the USB port. A by-id name follows the serial number: only the
# wrist camera and the crucible camera have a serial of their own, so only they use one.
DEVICE = re.compile(r"/dev/v4l/by-(?:path|id)/[A-Za-z0-9_.:+-]{1,255}")
# The crucible camera. Its by-id name has no serial number on USB 2, so match the product.
YUYV_DEVICE = re.compile(r"/dev/v4l/by-id/usb-Arducam_Arducam_B0497_[A-Za-z0-9_.:+-]*")
YUYV_MODE = (1920, 1080, 30)
YUYV_STILL_MODE = (3840, 2160, 15)
# JPEG quality of the encoded YUYV frames: ffmpeg -q:v, 2 (best) to 31.
YUYV_JPEG_QUALITY = 3
# go2rtc stops an exec source with SIGKILL by default, at any point in a frame. A stop near the
# end of a frame can hang the crucible camera's firmware. On SIGTERM, ffmpeg finishes the frame
# that it reads and then closes the camera. go2rtc sends SIGKILL if ffmpeg runs 5 s after it.
YUYV_STOP = "#killsignal=15#killtimeout=5"
# The largest MJPEG mode, for a full-resolution still: AC410, then the wrist camera.
STILL_MODE = (4000, 3000, 15)
WRIST_STILL_MODE = (3840, 2160, 30)
MODE = re.compile(r"([1-9][0-9]{0,3})x([1-9][0-9]{0,3})@([1-9][0-9]{0,2})")


def yuyv(device):
    """True for the crucible camera, which sends YUYV only."""
    return YUYV_DEVICE.fullmatch(device) is not None


def source(device, mode):
    """The go2rtc source of `device` at `mode` (width, height, fps).

    go2rtc reads MJPEG from V4L2 itself. For a YUYV camera, ffmpeg encodes MJPEG to a pipe:
    a pipe has no RTP limit, so a frame can be wider than 2040 pixels. go2rtc stops that
    ffmpeg with SIGTERM (`YUYV_STOP`).
    """
    width, height, fps = mode
    if yuyv(device):
        return (
            f"exec:ffmpeg -hide_banner -loglevel error -f v4l2 -input_format yuyv422"
            f" -video_size {width}x{height} -framerate {fps} -i {device}"
            f" -c:v mjpeg -q:v {YUYV_JPEG_QUALITY} -pix_fmt yuvj420p -f mjpeg -{YUYV_STOP}"
        )
    return (
        f"v4l2:device?video={device}&input_format=mjpeg&video_size={width}x{height}&framerate={fps}"
    )


def _text(value, name):
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string.")
    return value.strip()


def _device_slots(value):
    value = _text(value, "MG400_CAMERA_DEVICES")
    if not value:
        return []
    devices = [part.strip() for part in value.split(",")]
    if not 1 <= len(devices) <= 5:
        raise ValueError("MG400_CAMERA_DEVICES must list 1 to 5 slots or none.")
    for number, device in enumerate(devices, 1):
        if number not in ACTIVE_CAMERA_NUMBERS and not device:
            continue
        if not DEVICE.fullmatch(device) or device.rsplit("/", 1)[-1] in {".", ".."}:
            raise ValueError(f"Invalid camera device path: {device!r}")
    if len(set(devices)) != len(devices):
        raise ValueError("MG400_CAMERA_DEVICES must not repeat a device.")
    return devices


def _active(slots):
    return [slots[n - 1] for n in ACTIVE_CAMERA_NUMBERS if n <= len(slots)]


def camera_devices(value):
    """Return only active stable device paths in public camera order."""
    return _active(_device_slots(value))


@dataclass(frozen=True)
class CameraConfig:
    devices: tuple[str, ...]
    modes: tuple[tuple[int, int, int], ...]

    @property
    def count(self):
        return len(self.devices)

    @property
    def numbers(self):
        return ACTIVE_CAMERA_NUMBERS[: self.count]

    @property
    def streams(self):
        return tuple(f"camera{number}" for number in self.numbers)

    @property
    def preloaded(self):
        return tuple(
            stream
            for stream, (width, height, _) in zip(self.streams, self.modes)
            if width <= 1280 and height <= 720
        )

    @property
    def wrist(self):
        """Only the wrist camera needs a USB reset before reopening."""
        return tuple(
            device
            for device in self.devices
            if device.startswith("/dev/v4l/by-id/") and not yuyv(device)
        )

    @property
    def held(self):
        """Streams that go2rtc holds open: each preloaded stream, the wrist camera and the
        crucible camera.

        The wrist camera can refuse an open after a stream stop. A stream stop can hang the
        firmware of the crucible camera until a replug. So their streams do not stop.
        """
        return tuple(
            stream
            for stream, device in zip(self.streams, self.devices)
            if stream in self.preloaded or device in self.wrist or yuyv(device)
        )

    def large(self):
        """Streams above 1280x720."""
        return tuple(stream for stream in self.streams if stream not in self.preloaded)

    def _index(self, camera):
        if type(camera) is not int or camera not in self.numbers:
            raise ValueError("Camera must identify a configured stream.")
        return self.numbers.index(camera)

    def mode(self, camera):
        return self.modes[self._index(camera)]

    def still_mode(self, camera):
        """Use 4K for the Arducam and retain the existing mode of large MJPEG cameras."""
        index = self._index(camera)
        device = self.devices[index]
        if yuyv(device):
            return YUYV_STILL_MODE
        if self.streams[index] not in self.preloaded:
            return self.modes[index]
        return WRIST_STILL_MODE if device in self.wrist else STILL_MODE


def camera_configuration(settings):
    """Resolve the authoritative mode list or the compatible legacy size settings."""
    slots = _device_slots(settings.get("MG400_CAMERA_DEVICES", ""))
    devices = tuple(_active(slots))
    modes = _text(settings.get("MG400_CAMERA_MODES", ""), "MG400_CAMERA_MODES")
    sizes = _text(settings.get("MG400_CAMERA_CAPTURE_SIZES", ""), "MG400_CAMERA_CAPTURE_SIZES")
    if modes and sizes:
        raise ValueError("MG400_CAMERA_MODES and MG400_CAMERA_CAPTURE_SIZES cannot both be set.")
    if not devices:
        if modes or sizes:
            raise ValueError("Camera modes and capture sizes require configured camera devices.")
        return CameraConfig((), ())
    if not modes and not sizes:
        defaults = tuple(YUYV_MODE if yuyv(device) else (1280, 720, 30) for device in devices)
        return CameraConfig(devices, defaults)
    parts = [part.strip() for part in (modes or sizes).split(",")]
    name = "MG400_CAMERA_MODES" if modes else "MG400_CAMERA_CAPTURE_SIZES"
    if len(parts) != len(slots):
        raise ValueError(f"{name} must match the device slots. Leave slot 3 blank.")
    parsed = []
    for part, device in zip(_active(parts), devices):
        text = part if modes else part + "@30"
        match = MODE.fullmatch(text)
        mode = tuple(map(int, match.groups())) if match is not None else None
        if yuyv(device):
            if mode not in YUYV_MODES:
                raise ValueError(f"Unsupported crucible camera YUYV mode in {name}: {part!r}.")
        elif mode not in MJPEG_MODES:
            raise ValueError(f"Unsupported AC410 MJPEG mode in {name}: {part!r}.")
        parsed.append(mode)
    return CameraConfig(devices, tuple(parsed))
