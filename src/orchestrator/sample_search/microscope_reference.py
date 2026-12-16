"""Stable turret-reference evidence, separate from saved optical calibration."""


def encoder_reference(state):
    encoder = state.get("turret_encoder")
    if encoder is None:
        return None
    if not isinstance(encoder, dict):
        raise ValueError("The microscope encoder reference identity is unavailable.")
    values = {key: encoder.get(key) for key in ("boot_id", "reference_revision", "referenced")}
    if (
        any(
            type(values[key]) is not int or values[key] < 0
            for key in ("boot_id", "reference_revision")
        )
        or values["boot_id"] == 0
        or type(values["referenced"]) is not bool
    ):
        raise ValueError("The microscope encoder reference identity is unavailable.")
    return values
