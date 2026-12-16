"""Raw snapshot evidence from the service-owned camera, without motor commands."""

import math
import time

import cv2
import numpy as np

from .paths import private_open, run_path


def camera_settings(camera):
    settings = {
        "exposure_us": None,
        "gain": None,
        "auto_exposure": None,
        "preview_stabilization": getattr(camera, "stabilization_enabled", None),
        "crop": None,
        "binning": None,
    }
    for field, name in (("exposure_us", "get_exposure"), ("gain", "get_gain")):
        getter = getattr(camera, name, None)
        if getter is not None:
            settings[field] = getter()
    getter = getattr(getattr(camera, "sdk_camera", None), "get_AutoExpoEnable", None)
    if getter is not None:
        settings["auto_exposure"] = bool(getter())
    return settings


def save_raw_snapshot(service, job):
    service._check_job(job)
    instance, session = service.events.instance, service._camera_session
    for key, actual in (("expected_instance", instance), ("expected_camera_session", session)):
        if key in job.args and job.args[key] != actual:
            raise ValueError(f"Snapshot {key} changed")
    before_status = service._fresh_status(job)
    encoder_context = service._encoder_context(before_status)
    encoder_before = service._encoder_summary()
    camera = service._camera
    objective = service._objective_id
    settings = camera_settings(camera)
    first = camera.get_frame_packet(wait=False, raw=True)
    fence = max(job.args.get("after_id", -1), first[0] if first else -1)
    deadline = time.monotonic() + 2.0
    packet = None
    while time.monotonic() < deadline:
        service._check_job(job)
        candidate = camera.get_frame_packet(after_id=fence, timeout=0.25, raw=True)
        if candidate is None:
            continue
        ident, received, pixels = candidate
        if type(ident) is not int or ident < 0:
            raise RuntimeError("Invalid raw microscope frame ID")
        if ident <= fence:
            continue
        if (
            type(received) not in (float, int)
            or not math.isfinite(received)
            or not isinstance(pixels, np.ndarray)
            or pixels.dtype != np.uint8
            or pixels.ndim not in (2, 3)
            or not pixels.shape[0]
            or not pixels.shape[1]
            or pixels.shape[0] * pixels.shape[1] > 16_000_000
            or (pixels.ndim == 3 and pixels.shape[2] not in (1, 3, 4))
        ):
            raise RuntimeError("Invalid raw microscope frame")
        packet = candidate
        break
    service._check_job(job)
    if packet is None:
        raise RuntimeError("No fresh raw microscope frame")
    # Refreshing encoder status can clear the cached lens when unreferenced.
    # Preserve any objective change already observed during frame acquisition.
    objective_at_receipt = service._objective_id
    after_status = service._fresh_status(job)
    encoder_after = service._encoder_summary()
    if (
        service._encoder_context(after_status) != encoder_context
        or encoder_after["referenced"] != encoder_before["referenced"]
    ):
        raise RuntimeError("Objective encoder reference changed during raw capture")
    after_settings = camera_settings(camera)
    if (
        service.events.instance != instance
        or service._camera_session != session
        or service._camera is not camera
        or objective_at_receipt != objective
        or service._objective_id != objective
        or any(settings[key] != after_settings[key] for key in ("crop", "binning"))
        or (first is not None and first[2].shape != packet[2].shape)
    ):
        raise RuntimeError("Microscope acquisition state changed during raw capture")
    root = service._runs_root
    destination = run_path(job.args.get("path", f"microscope/{job.ident}.png"), root)
    ok, encoded = cv2.imencode(".png", packet[2])
    if not ok:
        raise RuntimeError("Microscope snapshot could not be encoded")
    service._check_job(job)
    with private_open(destination, "xb", root=root) as output:
        output.write(encoded.tobytes())
    service._check_job(job)
    return {
        "path": str(destination),
        "frame_id": packet[0],
        "captured_at": packet[1],
        "timestamp_kind": "frame_received",
        "timestamp_clock": "unix",
        "sequence_fence": fence,
        "instance": instance,
        "camera_session": session,
        "objective_id": objective,
        "objective_id_after": service._objective_id,
        "objective_state_source": "service_state",
        "turret_encoder_before": encoder_before,
        "turret_encoder_after": encoder_after,
        "width": int(packet[2].shape[1]),
        "height": int(packet[2].shape[0]),
        "image_space": "raw",
        "stabilized": False,
        "camera_settings": settings,
        "camera_settings_before": settings,
        "camera_settings_after": after_settings,
        "settings_stable": settings == after_settings,
        "settings_sampling": "around_frame_receipt",
        "demo": service.demo,
    }
