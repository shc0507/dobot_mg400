"""Trench camera measurement on stored frames (no camera, no device)."""

import json
import struct
import tomllib
from pathlib import Path

import cv2
import numpy as np
import pytest

from vision import wrist_camera
from vision.trench_camera import camera, config, detect, measure, register, stream, view

FIX = Path(__file__).parent / "fixtures" / "trench_camera"
META = json.loads((FIX / "fixtures.json").read_text())
EXP = json.loads((FIX / "expected.json").read_text())
SHIFT = tuple(META["shift_px"])


@pytest.fixture(scope="module")
def s():
    return config.load()


def canvas(name, crop_key="trench_crop", background=None):
    crop = cv2.imread(str(FIX / f"{name}.jpg"), cv2.IMREAD_GRAYSCALE)
    width, height = META["size"]
    full = np.zeros((height, width), np.uint8) if background is None else background.copy()
    x0, y0 = META[crop_key][:2]
    full[y0 : y0 + crop.shape[0], x0 : x0 + crop.shape[1]] = crop
    return cv2.cvtColor(full, cv2.COLOR_GRAY2BGR)


@pytest.fixture(scope="module")
def frames():
    return {n: canvas(n) for n in ("ref_empty", "held", "landed", "ref_chip", "cup", "lift")}


@pytest.fixture(scope="module")
def dets(s, frames):
    return {n: detect.detect(frames[n], s, SHIFT) for n in ("ref_empty", "ref_chip", "landed")}


def close(got, want, tol, path=""):
    if isinstance(want, dict):
        for k, v in want.items():
            close(got[k], v, tol, f"{path}/{k}")
    elif isinstance(want, list):
        assert len(got) == len(want), path
        for i, (a, b) in enumerate(zip(got, want)):
            close(a, b, tol, f"{path}[{i}]")
    elif isinstance(want, float):
        assert got == pytest.approx(want, abs=tol), path
    else:
        assert got == want, path


def texture(seed=3):
    """A deterministic textured scene for the drift check (std well over 6 in every patch)."""
    rng = np.random.default_rng(seed)
    small = rng.integers(0, 255, (270, 480), dtype=np.uint8)
    return cv2.GaussianBlur(
        cv2.resize(small, (3840, 2160), interpolation=cv2.INTER_CUBIC), (9, 9), 0
    )


# ---------------------------------------------------------------- settings
def test_settings_load_and_agree_with_the_chip_transfer(s):
    transfer = tomllib.loads((config.ROOT / "config" / "chip_transfer.toml").read_text())
    assert transfer["paths"]["trench_camera"] == "config/trench_camera.toml"
    assert transfer["trench"]["centre"] == s.trench["centre"]
    assert transfer["trench"]["wide_y"] == s.trench["wide_y"]
    assert s.registration["axis_deg"] == -0.44
    assert len(s.seed_h) == 3 and s.base_det["shift_px"] == [280, -294]


@pytest.mark.parametrize(
    "key, value",
    [
        ("trench.chip_thickness", 2.0),
        ("detect.rows", [1600, 1230]),
        ("camera.size", [1920, 1080]),
        ("camera.controls", [["gain", "high"]]),
        ("trench.centre", [400.0, -91.0]),
    ],
)
def test_settings_refuse_bad_values(key, value):
    with pytest.raises(config.ConfigError):
        config.load(overrides={key: value})


# ---------------------------------------------------------------- trench and chip
def test_empty_trench_reference(s, dets):
    det = dets["ref_empty"]
    assert det["chip"] is None and not det["ends_from_reference"]
    assert max(det["lines_px"][k]["mad_px"] for k in ("outL", "outR")) < 2.0
    close(det, {k: v for k, v in EXP["detect_empty"].items() if k != "chip"}, 0.01)
    assert view.trench_consistent(det, s.base_det, s) == tuple(EXP["consistent_empty"])


def test_chip_in_the_trench_and_the_landing_check(dets):
    for name, key in (("ref_chip", "detect_chip"), ("landed", "detect_landed")):
        close(dets[name]["chip"], EXP[key]["chip"], 1e-3)
    chip = dets["landed"]["chip"]
    assert chip["offset_from_trench_centre"][1] == pytest.approx(0.079, abs=0.01)
    assert abs(chip["yaw_to_arm_x_deg"]) < 1.0 and 3.0 < chip["width"] < 3.6


def test_poor_end_fit_uses_the_reference_ends(s, frames, dets):
    ref = dets["ref_empty"]["lines_px"]
    ends = {k: {**ref[k], "b": ref[k]["b"] + 1.0} for k in ("near", "step")}
    strict = config.load(overrides={"detect.ends_mad_max_px": -1.0})
    det = detect.detect(frames["ref_empty"], strict, SHIFT, ref_ends=ends)
    assert det["ends_from_reference"]
    assert det["lines_px"]["near"]["b"] == pytest.approx(ends["near"]["b"])
    loose = detect.detect(frames["ref_empty"], s, SHIFT, ref_ends=ends)
    assert not loose["ends_from_reference"]


def test_detect_writes_overlays(s, frames, tmp_path):
    detect.detect(frames["landed"], s, SHIFT, out_prefix=str(tmp_path / "t_after"))
    assert (tmp_path / "t_after_overlay.jpg").stat().st_size > 0
    assert (tmp_path / "t_after_topview.jpg").stat().st_size > 0


# ---------------------------------------------------------------- cup and held chip
def test_cup_reading(s, frames, dets, tmp_path):
    got = measure.cup(frames["cup"], frames["ref_chip"], dets["ref_chip"], s, tmp_path / "c.jpg")
    close(got, EXP["cup"], 1e-3)
    assert (tmp_path / "c.jpg").exists()


def test_cup_reading_without_a_cup(s, frames, dets):
    assert measure.cup(frames["ref_chip"], frames["ref_chip"], dets["ref_chip"], s) is None


def test_held_chip(s, frames, dets):
    got = measure.held_chip(frames["held"], frames["ref_empty"], dets["ref_empty"], s)
    close(got, EXP["held"], 1e-3)
    assert got["yaw_deg"] == pytest.approx(3.71, abs=0.01)


def test_floor_chip_gone(frames, dets):
    got = measure.floor_chip_gone(frames["lift"], frames["ref_chip"], dets["ref_chip"])
    close(got, EXP["floor"], 1e-3)
    assert got["now"] > got["ref"] + 20
    assert measure.floor_chip_gone(frames["lift"], frames["ref_empty"], {"chip": None}) is None


# ---------------------------------------------------------------- view
def test_crucible_shift(s, frames):
    assert view.crucible_shift(frames["ref_empty"], frames["landed"], s)[:2] == (0, 0)
    moved = np.roll(np.roll(frames["ref_empty"], 7, axis=1), -4, axis=0)
    dx, dy, score = view.crucible_shift(frames["ref_empty"], moved, s)
    assert (dx, dy) == (7, -4) and score > 0.95


def test_drift_check_verdicts(s):
    base = texture()
    eye = np.eye(3)
    assert view.check_frame(base, base, eye, s)["verdict"] == "ok"
    # A turn: every point moves by 1 homography (small pan and roll).
    turn = np.array([[0.9995, -0.012, 60.0], [0.012, 0.9995, -25.0], [0.0, 0.0, 1.0]])
    turned = cv2.warpPerspective(base, turn, (3840, 2160), borderMode=cv2.BORDER_REFLECT)
    r = view.check_frame(turned, base, eye, s)
    assert r["verdict"] == "turned" and r["parallax"]["p90_px"] < 1.5
    warped_back = view.warp(turned, r["H"])
    assert (
        np.abs(warped_back[300:1800, 300:3500].astype(float) - base[300:1800, 300:3500]).mean() < 3
    )
    assert view.check_frame(turned, base, r["H"], s)["verdict"] == "ok"
    # Another scene.
    assert view.check_frame(texture(9), base, eye, s)["verdict"] == "no_fit"


def test_drift_check_refuses_a_turn_correction_with_parallax(s, monkeypatch):
    """A sideways move: the near scene (stage plate, bottom rows) shifts against the far scene."""
    far = [(x, 300, 0.0, 0.0, 0.9) for x in range(300, 3500, 350)]
    near = [(x, 1700, 2.5, 0.0, 0.9) for x in range(300, 3500, 350)]
    monkeypatch.setattr(view, "parallax", lambda *a: far + near)
    base = texture()
    r = view.check_frame(base, base, np.eye(3), s)
    assert r["verdict"] == "moved" and r["parallax"]["near_vs_far_px"] == 2.5


def test_view_store_apply_and_rollback(tmp_path):
    store = view.ViewStore(tmp_path / "camera4", np.eye(3).tolist())
    assert store.load()["H"] == np.eye(3).tolist() and store.names() == []
    H = [[1, 0, 5.0], [0, 1, -2.0], [0, 0, 1]]
    fit = {"H": H, "cc": 0.9, "drift": {}, "parallax": {}}
    current, name = store.apply(fit, "test turn")
    assert store.load()["H"] == H and current["archived_previous"] == name
    assert store.rollback() == name
    assert store.load()["H"] == np.eye(3).tolist() and len(store.names()) == 2
    with pytest.raises(KeyError):
        store.rollback("nothing")


# ---------------------------------------------------------------- wrist registration
def test_wrist_registration(s):
    images = [canvas(f"wrist_{i}", "wrist_crop") for i in range(8)]
    model = wrist_camera.load(FIX / "wrist.json")
    got, med = register.register(images, META["wrist_pose"], model, s)
    close(got, EXP["register"], 1e-3)
    assert got["ok"] and got["width"] == pytest.approx(4.616, abs=0.01)
    assert med.shape == (300, 975)


# ---------------------------------------------------------------- stream and controls
def test_split_jpegs():
    frames, rest = stream.split_jpegs(b"xx\xff\xd8a\xff\xd9\xff\xd8b\xff\xd9\xff\xd8c")
    assert frames == [b"\xff\xd8a\xff\xd9", b"\xff\xd8b\xff\xd9"] and rest == b"\xff\xd8c"


class FakeResponse:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def read1(self, n):
        return self.chunks.pop(0) if self.chunks else b""

    def close(self):
        self.chunks = []


def jpeg(image):
    return cv2.imencode(".jpg", image)[1].tobytes()


def test_stream_reads_frames_and_reports_a_stop():
    tick = iter(range(100, 1000))
    data = jpeg(np.full((108, 192, 3), 128, np.uint8))
    chunks = [data[:50], data[50:] + data]
    s = stream.Stream(
        "http://x", opener=lambda u, timeout: FakeResponse(chunks), clock=lambda: next(tick)
    )
    s.open()
    with pytest.raises(stream.StreamError):  # the fake stream has ended: no newer frame comes
        s.latest(10_000, 0.5)
    s.close()
    image = stream.decode(data, (3840, 2160))
    assert image.shape == (2160, 3840, 3)


def test_stream_open_fails_without_frames():
    s = stream.Stream("http://x", opener=lambda u, timeout: FakeResponse([b"no jpeg"]), attempts=1)
    with pytest.raises(stream.StreamError):
        s.open()


def test_set_controls_by_name():
    names = {
        0x00980900: "Brightness",
        0x009A0901: "Auto Exposure",
        0x009A0902: "Exposure Time, Absolute",
    }
    order = sorted(names)
    values = {}

    def ioctl(fd, request, buf):
        if request == stream.QUERYCTRL:
            cid = struct.unpack_from("I", buf)[0] & ~stream.NEXT_CTRL
            nxt = [c for c in order if c > cid]
            if not nxt:
                raise OSError("end")
            struct.pack_into("II32s", buf, 0, nxt[0], 1, names[nxt[0]].encode())
        elif request == stream.S_CTRL:
            cid, value = struct.unpack("Ii", buf)
            values[cid] = value
        elif request == stream.G_CTRL:
            cid = struct.unpack_from("I", buf)[0]
            struct.pack_into("Ii", buf, 0, cid, values[cid])

    class Dev:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def fileno(self):
            return 3

    got = stream.set_controls(
        "/dev/fake",
        [("auto_exposure", 1), ("exposure_time_absolute", 80)],
        ioctl=ioctl,
        opener=lambda *a, **k: Dev(),
    )
    assert got == {"auto_exposure": 1, "exposure_time_absolute": 80}
    with pytest.raises(KeyError):
        stream.set_controls("/dev/fake", [("gain", 1)], ioctl=ioctl, opener=lambda *a, **k: Dev())
    assert stream.set_controls("/dev/fake", []) == {}


# ---------------------------------------------------------------- the chip transfer interface
class FakeStream:
    def __init__(self, image):
        self.data = jpeg(image)
        self.opened = 0

    def open(self):
        self.opened += 1

    def close(self):
        pass

    def latest(self, after, timeout):
        return self.data


@pytest.fixture
def scene():
    return canvas("ref_empty", background=texture())


def make_camera(scene, tmp_path, image=None, base_shift=SHIFT):
    settings = config.load(overrides={"camera.controls": []})
    settings.seed_h = np.eye(3).tolist()
    settings.base_det = {**settings.base_det, "shift_px": list(base_shift)}
    return camera.TrenchCamera(
        settings,
        base=scene,
        stream=FakeStream(scene if image is None else image),
        state_dir=tmp_path / "camera4",
    )


def test_camera_reference_flow(scene, tmp_path):
    cam = make_camera(scene, tmp_path)
    notes = []
    cam.open(lambda what, **kw: notes.append(what))
    image = cam.capture(tmp_path / "t_ref.jpg")
    assert (tmp_path / "t_ref_raw.jpg").exists() and image.shape == (2160, 3840, 3)
    image = cam.drift_check(lambda what, **kw: notes.append((what, kw.get("verdict"))), "ref")
    assert ("camera4 drift check", "ok") in notes
    det = cam.detect(image, str(tmp_path / "t_ref"), "auto")
    assert tuple(det["shift_px"]) == SHIFT and det["chip"] is None
    ok, _ = cam.consistent(det)
    assert ok
    assert cam.shift(tmp_path / "t_ref.jpg", image)[:2] == (0, 0)
    assert cam.rows == (1230, 1600)
    cam.close()


def test_camera_corrects_a_turn_and_stops_when_asked(scene, tmp_path):
    turn = np.array([[0.9995, -0.012, 60.0], [0.012, 0.9995, -25.0], [0.0, 0.0, 1.0]])
    turned = cv2.warpPerspective(scene, turn, (3840, 2160), borderMode=cv2.BORDER_REFLECT)
    cam = make_camera(scene, tmp_path, image=turned)
    cam.capture(tmp_path / "t_a.jpg")
    with pytest.raises(camera.CameraStop) as stop:
        cam.drift_check(lambda *a, **k: None, "a", auto=False)
    assert stop.value.code == "CAMERA_TURNED"
    cam.drift_check(lambda *a, **k: None, "a")
    assert cam.views.path.exists() and len(cam.views.names()) == 1
    assert view.check_frame(turned, scene, cam.view["H"], cam.s)["verdict"] == "ok"


def test_camera_readings_against_a_reference(s, frames, dets, tmp_path, scene):
    ref_path = tmp_path / "t_ref_chip.jpg"
    cv2.imwrite(str(ref_path), frames["ref_chip"], [cv2.IMWRITE_JPEG_QUALITY, 100])
    ref = {"path": str(ref_path), "det": dets["ref_chip"]}
    cam = make_camera(scene, tmp_path, image=frames["cup"])
    got = cam.cup(tmp_path / "t_servo0.jpg", ref)
    assert got["ok"] and got["width_mm"] == pytest.approx(EXP["cup"]["width_mm"], abs=0.05)
    assert (tmp_path / "c_servo0.jpg").exists()
    cam.stream = FakeStream(frames["landed"])
    cam.capture(tmp_path / "t_after.jpg")
    landed = cam.verify(tmp_path / "t_after.jpg", ref)
    assert landed["centre_arm"] == pytest.approx(
        EXP["detect_landed"]["chip"]["centre_arm"], abs=0.03
    )
    assert set(landed) >= {"offset_from_trench_centre", "gap_to_rims_mm", "yaw_to_arm_x_deg"}


def test_camera_needs_the_base_frame(tmp_path):
    settings = config.load(overrides={"paths.base_frame": str(tmp_path / "missing.jpg")})
    with pytest.raises(camera.AssetMissing):
        camera.TrenchCamera(settings, stream=FakeStream(np.zeros((8, 8, 3), np.uint8)))


def test_camera_open_reports_controls_that_fail(scene, tmp_path):
    cam = make_camera(scene, tmp_path)
    cam.s.camera["controls"] = [["gain", 100]]

    def refuse(device, controls):
        raise OSError("no device")

    cam.controls = refuse
    with pytest.raises(camera.CameraStop) as stop:
        cam.open(lambda *a, **k: None)
    assert stop.value.code == "CAMERA4"


def test_view_maintenance_command(tmp_path, capsys, monkeypatch):
    from vision.trench_camera import __main__ as cli

    base = texture()
    cv2.imwrite(str(tmp_path / "base.jpg"), base, [cv2.IMWRITE_JPEG_QUALITY, 98])
    text = config.CONFIG.read_text()
    text = text.replace("/var/lib/mg400/cameras/trench-base.jpg", str(tmp_path / "base.jpg"))
    text = text.replace(
        "/home/olares/console-work/mark/investigations/bench-runs/chip_transfer/camera4",
        str(tmp_path / "camera4"),
    )
    settings = tmp_path / "trench_camera.toml"
    settings.write_text(text)
    view_doc = json.loads(config.VIEW.read_text())
    view_doc["seed_view"]["H"] = np.eye(3).tolist()
    view_doc["base_frame_sha256"] = None
    (tmp_path / "trench.json").write_text(json.dumps(view_doc))
    turn = np.array([[0.9995, -0.012, 60.0], [0.012, 0.9995, -25.0], [0.0, 0.0, 1.0]])
    turned = cv2.warpPerspective(base, turn, (3840, 2160), borderMode=cv2.BORDER_REFLECT)
    cv2.imwrite(str(tmp_path / "t_ref_raw.jpg"), turned, [cv2.IMWRITE_JPEG_QUALITY, 98])

    monkeypatch.setattr(config, "VIEW", tmp_path / "trench.json")

    def run(*args):
        code = cli.main([*args, "--config", str(settings)])
        return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    code, out = run("check", str(tmp_path / "t_ref_raw.jpg"))
    assert code == 0 and out["verdict"] == "turned" and not out["recalibrated"]
    code, out = run("recalibrate", str(tmp_path / "t_ref_raw.jpg"))
    assert code == 0 and out["recalibrated"]
    code, out = run("check", str(tmp_path / "t_ref_raw.jpg"))
    assert out["verdict"] == "ok"
    code, out = run("status")
    assert len(out["archive"]) == 1 and out["view"]["how"].startswith("recalibrate")
    code, out = run("rollback")
    assert code == 0 and out["ok"]
    code, out = run("rollback", "nothing")
    assert code == 1


def test_base_frame_asset_is_the_frame_of_the_base_view():
    assets = tomllib.loads((config.ROOT / "config" / "assets.toml").read_text())
    entry = assets["trench-camera-base"]
    settings = config.load()
    assert entry["install"] == settings.paths["base_frame"]
    assert entry["sha256"] == settings.base_view["base_frame_sha256"]
