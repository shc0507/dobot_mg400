import threading
from types import SimpleNamespace

import pytest

from toupcam_camera.camera import MicroscopeCamera
from toupcam_camera.capture import ToupcamCapture
from toupcam_camera.settings import configure, read_settings, white_balance_once


class Camera:
    def __init__(self):
        self.auto, self.exposure, self.gain = 1, 14050, 100
        self.writes = []

    def get_AutoExpoEnable(self):
        return self.auto

    def get_ExpoTime(self):
        return self.exposure

    def get_ExpoAGain(self):
        return self.gain

    def get_ExpTimeRange(self):
        return 100, 1000000, 10000

    def get_ExpoAGainRange(self):
        return 100, 500, 100

    def get_TempTint(self):
        return 6503, 1000

    def put_AutoExpoEnable(self, value):
        self.writes.append(("auto", value))
        self.auto = value

    def put_ExpoTime(self, value):
        self.writes.append(("exposure", value))
        self.exposure = value

    def put_ExpoAGain(self, value):
        self.writes.append(("gain", value))
        self.gain = value

    def AwbOnce(self):
        self.writes.append(("white_balance",))


def test_settings_reads_real_values_and_ranges_without_sdk_writes():
    camera = Camera()
    settings = read_settings(camera)
    assert settings["values"] == {"auto_exposure": True, "exposure_us": 14050, "gain": 100}
    assert settings["ranges"]["exposure_us"] == {"min": 100, "max": 1000000, "default": 10000}
    assert all(settings["supported"].values())
    assert settings["errors"] == {} and camera.writes == []


def test_unsupported_reads_remain_explicit_and_do_not_disable_other_controls():
    camera = Camera()
    camera.get_ExpTimeRange = lambda: (500, 100, 300)
    camera.get_TempTint = None
    settings = read_settings(camera)
    assert settings["ranges"]["exposure_us"] is None
    assert not settings["supported"]["exposure_us"]
    assert not settings["supported"]["white_balance"]
    assert settings["supported"]["gain"]
    assert "exposure_us_range" in settings["errors"]
    assert "white_balance" in settings["errors"]
    assert camera.writes == []
    missing = read_settings(SimpleNamespace())
    assert not any(missing["supported"].values())
    assert all(v is None for v in missing["values"].values())


def test_manual_values_disable_auto_first_and_return_actual_readback():
    camera = Camera()
    result = configure(camera, {"gain": 200, "exposure_us": 20000, "auto_exposure": False})
    assert camera.writes == [("auto", 0), ("exposure", 20000), ("gain", 200)]
    assert result["values"] == {"auto_exposure": False, "exposure_us": 20000, "gain": 200}
    configure(camera, {"auto_exposure": True})
    assert camera.writes[-1] == ("auto", 1)
    assert camera.exposure == 20000 and camera.gain == 200


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"resolution": 720},
        {"auto_exposure": 0},
        {"gain": True},
        {"auto_exposure": False, "gain": 501},
        {"auto_exposure": False, "exposure_us": 99},
        {"auto_exposure": False, "exposure_us": float("nan")},
        {"auto_exposure": False, "exposure_us": 20000, "gain": 0},
        {"auto_exposure": True, "exposure_us": 20000},
        {"exposure_us": 20000},
    ],
)
def test_invalid_requests_make_no_partial_writes(settings):
    camera = Camera()
    with pytest.raises(ValueError):
        configure(camera, settings)
    assert camera.writes == []


def test_partial_write_failure_is_reported_without_claiming_rollback():
    camera = Camera()

    def fail(_value):
        raise OSError("USB control failed")

    camera.put_ExpoTime = fail
    with pytest.raises(RuntimeError, match="Some settings may have changed; refresh"):
        configure(camera, {"auto_exposure": False, "exposure_us": 20000, "gain": 200})
    assert camera.writes == [("auto", 0)]
    assert read_settings(camera)["values"]["auto_exposure"] is False


def test_cancellation_prevents_remaining_writes():
    camera, cancel = Camera(), threading.Event()
    original = camera.put_AutoExpoEnable

    def apply_then_cancel(value):
        original(value)
        cancel.set()

    camera.put_AutoExpoEnable = apply_then_cancel
    with pytest.raises(RuntimeError, match="cancelled"):
        configure(camera, {"auto_exposure": False, "exposure_us": 20000}, cancel=cancel)
    assert camera.writes == [("auto", 0)]
    with pytest.raises(RuntimeError, match="cancelled"):
        white_balance_once(camera, cancel=cancel)
    assert camera.writes == [("auto", 0)]


def test_white_balance_only_requests_sdk_once_without_exposure_changes():
    camera = Camera()
    result = white_balance_once(camera)
    assert camera.writes == [("white_balance",)]
    assert result["values"] == {"auto_exposure": True, "exposure_us": 14050, "gain": 100}


def test_camera_settings_use_existing_open_capture_and_reject_closed_owner():
    source = ToupcamCapture.__new__(ToupcamCapture)
    source._callback_lock = threading.RLock()
    source._closed, source.camera = False, Camera()
    camera = MicroscopeCamera()
    camera._source = source
    assert camera.get_camera_settings()["values"]["gain"] == 100
    camera.configure_camera({"auto_exposure": False, "gain": 150})
    camera.auto_white_balance()
    assert source.camera.writes == [("auto", 0), ("gain", 150), ("white_balance",)]
    source._closed = True
    for operation in (
        camera.get_camera_settings,
        lambda: camera.configure_camera({"auto_exposure": True}),
        camera.auto_white_balance,
    ):
        with pytest.raises(RuntimeError, match="closed"):
            operation()
    camera._source = None
    with pytest.raises(RuntimeError, match="not open"):
        camera.get_camera_settings()


def test_settings_read_finishes_before_capture_handle_is_closed():
    source = ToupcamCapture.__new__(ToupcamCapture)
    source._callback_lock = threading.RLock()
    source._closed, source.camera = False, Camera()
    source._publish = lambda _value: None
    entered, proceed, closing, closed = (threading.Event() for _ in range(4))
    source.camera.Stop = lambda: None
    source.camera.Close = closed.set
    errors, result = [], []

    def get_auto():
        entered.set()
        assert proceed.wait(3)
        assert not closed.is_set()
        return 1

    source.camera.get_AutoExpoEnable = get_auto

    def reader():
        try:
            result.append(source.get_camera_settings())
        except BaseException as exc:
            errors.append(exc)

    def closer():
        closing.set()
        source.release()

    read_thread, close_thread = threading.Thread(target=reader), threading.Thread(target=closer)
    read_thread.start()
    try:
        assert entered.wait(3)
        close_thread.start()
        assert closing.wait(3)
        assert not closed.wait(0.05)
    finally:
        proceed.set()
        read_thread.join(3)
        if close_thread.ident:
            close_thread.join(3)
    assert not read_thread.is_alive() and not close_thread.is_alive()
    assert not errors and result[0]["values"]["auto_exposure"] is True
    assert closed.is_set() and source.camera is None
