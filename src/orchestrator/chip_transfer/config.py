"""Load and check config/chip_transfer.toml.

The loader refuses a file that would let the tool send a move over the speed cap, an unchecked
approach leg above the trench zone, or a release height outside the contact zones.
"""

import math
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config" / "chip_transfer.toml"
WRIST = ROOT / "config" / "cameras" / "wrist.json"


class ConfigError(ValueError):
    """The chip transfer configuration is not usable."""


@dataclass(frozen=True)
class Waypoint:
    xy: object  # "PARK", "goal" or (x, y)
    z: float
    speed: int

    def pose(self, park, goal, r):
        if self.xy == "PARK":
            xy = park
        elif self.xy == "goal":
            xy = goal
        else:
            xy = self.xy
        return (float(xy[0]), float(xy[1]), self.z, float(r))


class Settings:
    """Sections of the TOML file as attribute dictionaries: ``cfg.arm["speed_cap"]``."""

    def __init__(self, data, source=None):
        self.source = source
        self.data = data
        for name in ("arm", "tray", "route", "stage", "vacuum", "trench", "foreign", "furnace"):
            setattr(self, name, _section(data, name))
        self.tube = data.get("tube", {})
        self.pick_check = data.get("pick_check", {})
        self.paths = data.get("paths", {})
        approach = _section(self.trench, "approach")
        self.approach_in = [_waypoint(w) for w in approach.get("in", [])]
        self.approach_out = [_waypoint(w) for w in approach.get("out", [])]
        self.approach_low = [(float(w["z"]), int(w["speed"])) for w in approach.get("low", [])]
        self.low_last_speed = int(approach.get("low_last_speed", 0))
        self.registration_pose = tuple(float(v) for v in approach.get("registration_pose", ()))
        self.park = tuple(float(v) for v in self.arm["park"])
        self.travel_z = float(self.arm["travel_z"])
        self.look = tuple(float(v) for v in self.tray["look"])
        self.check()

    def check(self):
        cap, cz = int(self.arm["speed_cap"]), float(self.trench["checked_low"])
        if not 1 <= cap <= 20:
            raise ConfigError(f"arm.speed_cap {cap} outside 1..20")
        if not self.approach_in or not self.approach_out:
            raise ConfigError("trench.approach needs 'in' and 'out' waypoints")
        for w in self.approach_in + self.approach_out:
            if w.z < cz - 0.01 or not 1 <= w.speed <= cap:
                raise ConfigError(f"approach waypoint {w} under Z {cz} or speed outside 1..{cap}")
        if self.approach_in[-1].xy != "goal" or abs(self.approach_in[-1].z - cz) > 0.01:
            raise ConfigError(f"approach 'in' must end over the goal at Z {cz}")
        if (
            self.approach_out[-1].xy != "PARK"
            or abs(self.approach_out[-1].z - self.travel_z) > 0.01
        ):
            raise ConfigError("approach 'out' must end at PARK at travel height")
        for z, speed in self.approach_low:
            if not z < cz or not 1 <= speed <= 5:
                raise ConfigError(f"low leg Z {z} must be under {cz} at speed 1..5")
        if not 1 <= self.low_last_speed <= 5:
            raise ConfigError("approach.low_last_speed outside 1..5")
        if len(self.registration_pose) != 4 or self.registration_pose[2] < 100:
            raise ConfigError("approach.registration_pose needs 4 values at Z >= 100")
        zmin = float(self.arm["z_min"])
        t = self.trench
        if not zmin <= float(t["release_z"]) <= float(t["servo_z"]):
            raise ConfigError(f"trench.release_z outside {zmin}..{t['servo_z']}")
        if min(t["recover_steps"] + t["thin_steps"] + [t["thin_touch_z"]]) < zmin:
            raise ConfigError(f"trench descent under arm.z_min {zmin}")
        if abs(float(t["y_bias"])) > 0.5:
            raise ConfigError("trench.y_bias over 0.5 mm")
        tray = self.tray
        if not float(tray["touch_low_z"]) <= float(tray["release_z"]) < float(tray["hover_z"]):
            raise ConfigError("tray.release_z outside touch_low_z..hover_z")
        if float(tray["chip_top_z"]) >= float(tray["touch_z"]) + 0.5:
            raise ConfigError("tray.chip_top_z above the touch height")
        for motor, pos in self.stage["out"] + self.stage["in"]:
            if motor not in ("bottom", "top") or not math.isfinite(float(pos)):
                raise ConfigError(f"stage move {motor} {pos}: only bottom and top move")
        if (
            not 0.05 <= float(self.stage["speed"]) <= 0.6
            or not 0.05 <= float(self.stage["trench_speed"]) <= 0.4
        ):
            raise ConfigError("stage.speed outside 0.05..0.6 or trench_speed outside 0.05..0.4")


def _section(data, name):
    value = data.get(name)
    if not isinstance(value, dict):
        raise ConfigError(f"missing section [{name}]")
    return value


def _waypoint(item):
    xy = item["xy"]
    if xy not in ("PARK", "goal"):
        xy = (float(xy[0]), float(xy[1]))
    return Waypoint(xy, float(item["z"]), int(item["speed"]))


def load(path=None, overrides=None):
    """Return Settings from the TOML file. overrides: {"section.key": value} for tests and flags."""
    path = Path(path) if path else CONFIG
    with open(path, "rb") as handle:
        data = tomllib.load(handle)
    for key, value in (overrides or {}).items():
        section, _, name = key.rpartition(".")
        target = data
        for part in section.split("."):
            target = target.setdefault(part, {})
        target[name] = value
    return Settings(data, source=str(path))
