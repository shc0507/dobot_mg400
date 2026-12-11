"""Read camera capabilities and apply explicit exposure settings to an open handle."""


def read_settings(camera):
    """Optional SDK reads do not change settings or hide unsupported controls."""
    errors = {}

    def read(name, getter, validate):
        try:
            value = getter()
            if not validate(value):
                raise ValueError("Camera returned an invalid value")
            return value
        except Exception as exc:
            errors[name] = f"{type(exc).__name__}: {exc}"
            return None

    auto = read(
        "auto_exposure",
        lambda: camera.get_AutoExpoEnable(),
        lambda v: type(v) is int and v in (0, 1, 2),
    )
    values = {
        "auto_exposure": None if auto is None else auto != 0,
        "exposure_us": read(
            "exposure_us", lambda: camera.get_ExpoTime(), lambda v: type(v) is int and v > 0
        ),
        "gain": read("gain", lambda: camera.get_ExpoAGain(), lambda v: type(v) is int and v > 0),
    }

    def limits(name, method):
        result = read(
            name + "_range",
            lambda: getattr(camera, method)(),
            lambda v: (
                isinstance(v, (tuple, list))
                and len(v) == 3
                and all(type(n) is int and n > 0 for n in v)
                and v[0] <= v[2] <= v[1]
            ),
        )
        return None if result is None else dict(zip(("min", "max", "default"), result, strict=True))

    ranges = {
        "exposure_us": limits("exposure_us", "get_ExpTimeRange"),
        "gain": limits("gain", "get_ExpoAGainRange"),
    }
    white_balance = read(
        "white_balance",
        lambda: camera.get_TempTint(),
        lambda v: isinstance(v, (tuple, list)) and len(v) == 2 and all(type(n) is int for n in v),
    )
    supported = {
        "auto_exposure": auto is not None and callable(getattr(camera, "put_AutoExpoEnable", None)),
        "exposure_us": values["exposure_us"] is not None
        and ranges["exposure_us"] is not None
        and callable(getattr(camera, "put_ExpoTime", None)),
        "gain": values["gain"] is not None
        and ranges["gain"] is not None
        and callable(getattr(camera, "put_ExpoAGain", None)),
        "white_balance": white_balance is not None and callable(getattr(camera, "AwbOnce", None)),
    }
    return {"values": values, "ranges": ranges, "supported": supported, "errors": errors}


def validate_settings(settings, current):
    """Validate every field before the first SDK write, including camera limits."""
    if (
        not isinstance(settings, dict)
        or not settings
        or set(settings) - {"auto_exposure", "exposure_us", "gain"}
    ):
        raise ValueError("Supply auto_exposure, exposure_us, or gain")
    for key, value in settings.items():
        if not current["supported"].get(key):
            raise ValueError(f"Camera control unavailable: {key}. Refresh camera settings.")
        if key == "auto_exposure":
            if type(value) is not bool:
                raise ValueError("auto_exposure must be boolean")
        else:
            limits = current["ranges"][key]
            if type(value) is not int or not limits["min"] <= value <= limits["max"]:
                raise ValueError(
                    f"{key} must be an integer from {limits['min']} to {limits['max']}"
                )
    if set(settings) & {"exposure_us", "gain"}:
        automatic = settings.get("auto_exposure", current["values"]["auto_exposure"])
        if automatic is not False:
            raise ValueError("Turn off auto exposure before setting exposure time or gain")


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise RuntimeError("Camera settings operation was cancelled")


def configure(camera, settings, *, cancel=None):
    check_cancel(cancel)
    current = read_settings(camera)
    validate_settings(settings, current)
    setters = {
        "auto_exposure": lambda v: camera.put_AutoExpoEnable(1 if v else 0),
        "exposure_us": lambda v: camera.put_ExpoTime(v),
        "gain": lambda v: camera.put_ExpoAGain(v),
    }
    # Auto must be disabled before a manual value can be applied. Validation
    # rejects auto=True together with manual values, so this order is unambiguous.
    for key, setter in setters.items():
        if key in settings:
            check_cancel(cancel)
            try:
                setter(settings[key])
            except Exception as exc:
                raise RuntimeError(
                    f"Could not apply {key}: {exc}. Some settings may have changed; "
                    "refresh camera settings."
                ) from exc
    check_cancel(cancel)
    return read_settings(camera)


def white_balance_once(camera, *, cancel=None):
    check_cancel(cancel)
    if not read_settings(camera)["supported"]["white_balance"]:
        raise ValueError("Automatic white balance is unavailable on this camera")
    check_cancel(cancel)
    camera.AwbOnce()
    check_cancel(cancel)
    # AwbOnce initiates the SDK operation; this is not convergence verification.
    return read_settings(camera)
