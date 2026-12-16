"""Stable stream numbers across current and legacy USB camera settings."""

import pytest

from cameras.config import camera_configuration, camera_devices

STAGE = "/dev/v4l/by-path/stage"
INSERT = "/dev/v4l/by-path/rail"
CRUCIBLE = "/dev/v4l/by-id/usb-Arducam_Arducam_B0497_123-video-index0"
WRIST = "/dev/v4l/by-id/usb-wrist-video-index0"
SLOTS = f"{STAGE},{INSERT},,{CRUCIBLE},{WRIST}"


@pytest.mark.parametrize("retired,mode", [("", ""), ("/dev/v4l/by-path/side", "1280x720@30")])
def test_crucible_and_wrist_retain_modes_and_numbers_without_opening_slot_three(retired, mode):
    slots = f"{STAGE},{INSERT},{retired},{CRUCIBLE},{WRIST}"
    config = camera_configuration(
        {
            "MG400_CAMERA_DEVICES": slots,
            "MG400_CAMERA_MODES": f"3840x2160@30,640x480@30,{mode},1280x720@10,3840x2160@30",
            "MG400_MICROSCOPE_SIDE_STREAM": "camera3",
        }
    )
    assert camera_devices(slots) == [STAGE, INSERT, CRUCIBLE, WRIST]
    assert config.devices == (STAGE, INSERT, CRUCIBLE, WRIST)
    assert config.numbers == (1, 2, 4, 5) and config.count == 4
    assert config.streams == ("camera1", "camera2", "camera4", "camera5")
    assert config.mode(4) == (1280, 720, 10)
    assert config.mode(5) == (3840, 2160, 30)
    assert config.still_mode(4) == (3840, 2160, 15)
    assert config.still_mode(5) == (3840, 2160, 30)
    assert config.wrist == (WRIST,)
    assert config.held == ("camera2", "camera4", "camera5")
    for number in (3, 6, True):
        with pytest.raises(ValueError):
            config.mode(number)
        with pytest.raises(ValueError):
            config.still_mode(number)


def test_defaults_and_legacy_sizes_preserve_yuyv_device_and_empty_slot():
    settings = {"MG400_CAMERA_DEVICES": SLOTS}
    config = camera_configuration(settings)
    assert config.mode(4) == (1920, 1080, 30)
    assert config.mode(5) == (1280, 720, 30)
    settings["MG400_CAMERA_CAPTURE_SIZES"] = "640x480,800x600,,1920x1080,3840x2160"
    config = camera_configuration(settings)
    assert config.mode(4) == (1920, 1080, 30)
    assert config.mode(5) == (3840, 2160, 30)


@pytest.mark.parametrize(
    "modes",
    [
        "1280x720@30,1280x720@30,1920x1080@30,3840x2160@30",
        "1280x720@30,1280x720@30,,3840x2160@30,3840x2160@30",
        "1280x720@30,1280x720@30,,1920x1080@30,1280x720@10",
    ],
)
def test_rejects_shifted_or_incompatible_usb_camera_modes(modes):
    with pytest.raises(ValueError):
        camera_configuration({"MG400_CAMERA_DEVICES": SLOTS, "MG400_CAMERA_MODES": modes})
