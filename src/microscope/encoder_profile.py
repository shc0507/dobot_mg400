"""Human-recorded AS5600 turret positions, independent of the current zero."""

import copy
import math
import uuid
from datetime import datetime, timezone

COUNTS_PER_ROTATION = 4096
SCHEMA_VERSION = 7


def counts_for_rotations(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not -244140.625 <= value <= 244140.625
        or not math.isfinite(value)
    ):
        raise ValueError("Turret rotations must be finite")
    scaled = value * COUNTS_PER_ROTATION
    count = math.floor(scaled + 0.5) if scaled >= 0 else math.ceil(scaled - 0.5)
    if not -1_000_000_000 <= count <= 1_000_000_000:
        raise ValueError("Turret rotations exceed the encoder range")
    return count


def new_profile(name, *, simulated=False):
    return validate_profile(
        {
            "schema_version": SCHEMA_VERSION,
            "profile_id": uuid.uuid4().hex,
            "name": name,
            "alignment": "encoder_rotations",
            "sensor": "AS5600",
            "simulated": simulated,
            "positions": {},
        }
    )


def record(status):
    return {
        "rotations": status.counts / COUNTS_PER_ROTATION,
        "raw_counts": status.raw,
        "reference_revision": status.revision,
        "boot_id": status.boot,
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
    }


def validate_profile(profile):
    fields = {
        "schema_version",
        "profile_id",
        "name",
        "alignment",
        "sensor",
        "positions",
        "simulated",
    }
    if not isinstance(profile, dict) or set(profile) != fields:
        raise ValueError("Invalid encoder turret profile fields")
    if (
        type(profile["schema_version"]) is not int
        or profile["schema_version"] != SCHEMA_VERSION
        or profile["alignment"] != "encoder_rotations"
        or profile["sensor"] != "AS5600"
        or type(profile["simulated"]) is not bool
    ):
        raise ValueError("Unsupported encoder turret profile")
    ident = profile["profile_id"]
    if (
        not isinstance(ident, str)
        or len(ident) != 32
        or any(c not in "0123456789abcdef" for c in ident)
    ):
        raise ValueError("Invalid turret profile ID")
    if (
        not isinstance(profile["name"], str)
        or not profile["name"].strip()
        or len(profile["name"]) > 120
    ):
        raise ValueError("Profile name must contain 1..120 characters")
    positions = profile["positions"]
    if not isinstance(positions, dict) or not set(positions) <= {"0", "1", "2", "3"}:
        raise ValueError("Encoder positions must use objective IDs 0..3")
    counts = []
    for ident in sorted(positions):
        value = positions[ident]
        if not isinstance(value, dict) or set(value) != {
            "rotations",
            "raw_counts",
            "reference_revision",
            "boot_id",
            "recorded_at",
        }:
            raise ValueError("Invalid turret position record")
        count = counts_for_rotations(value["rotations"])
        if ident == "0" and count != 0:
            raise ValueError("The 5x encoder position must be zero")
        for key, upper in (
            ("raw_counts", 4095),
            ("reference_revision", 2**32 - 1),
            ("boot_id", 2**32 - 1),
        ):
            if type(value[key]) is not int or not 0 <= value[key] <= upper:
                raise ValueError("Invalid encoder measurement evidence")
        if not isinstance(value["recorded_at"], str):
            raise ValueError("Invalid encoder recording time")
        try:
            stamp = datetime.fromisoformat(value["recorded_at"])
        except ValueError as error:
            raise ValueError("Invalid encoder recording time") from error
        if stamp.tzinfo is None:
            raise ValueError("Encoder recording time requires a timezone")
        counts.append(count)
    if positions and "0" not in positions:
        raise ValueError("Set the manual 5x zero before recording other lenses")
    if len(counts) > 1 and not (
        all(b > a for a, b in zip(counts, counts[1:]))
        or all(b < a for a, b in zip(counts, counts[1:]))
    ):
        raise ValueError("Recorded lenses must follow the non-wrapping 5x, 10x, 20x, 50x order")
    return copy.deepcopy(profile)


def ready(profile):
    return bool(
        profile
        and profile.get("schema_version") == SCHEMA_VERSION
        and set(profile.get("positions", {})) == {"0", "1", "2", "3"}
    )
