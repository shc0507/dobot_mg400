"""Load and check config/trench_camera.toml and the base view in config/cameras/trench.json."""

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / "config" / "trench_camera.toml"
VIEW = ROOT / "config" / "cameras" / "trench.json"

SECTIONS = ("camera", "paths", "trench", "detect", "view", "cup", "held", "registration")


class ConfigError(ValueError):
    """The trench camera configuration is not usable."""


class Settings:
    """Sections of the TOML file as dictionaries (``s.detect["rows"]``) and the base view."""

    def __init__(self, data, view, source=None):
        self.source = source
        self.data = data
        for name in SECTIONS:
            value = data.get(name)
            if not isinstance(value, dict):
                raise ConfigError(f"missing section [{name}]")
            setattr(self, name, value)
        self.base_view = view
        self.base_det = view["base_det"]
        self.seed_h = view["seed_view"]["H"]
        self.check()

    def check(self):
        t, d = self.trench, self.detect
        for key in ("wide_x", "wide_y", "outer_y"):
            lo, hi = (float(v) for v in t[key])
            if not lo < hi:
                raise ConfigError(f"trench.{key} must rise: {t[key]}")
        cx, cy = (float(v) for v in t["centre"])
        if not t["wide_x"][0] < cx < t["wide_x"][1] or not t["wide_y"][0] < cy < t["wide_y"][1]:
            raise ConfigError("trench.centre outside the wide part")
        if not 0 < float(t["chip_thickness"]) < float(t["depth"]):
            raise ConfigError("trench.chip_thickness must be under trench.depth")
        for key in ("rows", "out_left", "out_right", "rim_in", "near_y", "step_y"):
            lo, hi = (int(v) for v in d[key])
            if not 0 <= lo < hi:
                raise ConfigError(f"detect.{key} must be a rising pixel band: {d[key]}")
        width, height = (int(v) for v in self.camera["size"])
        if (width, height) != (3840, 2160):
            raise ConfigError("camera.size must be [3840, 2160]: the bands are in those pixels")
        for name, value in self.camera.get("controls", []):
            if not isinstance(name, str) or type(value) is not int:
                raise ConfigError(f"camera.controls entry {name!r}: name and integer value")
        if len(self.seed_h) != 3 or any(len(row) != 3 for row in self.seed_h):
            raise ConfigError("seed_view.H must be 3x3")
        edges = self.registration.get("edges", {})
        for key in ("outer_minus_y", "wide_minus_y_rim", "wide_plus_y_rim", "far_end_rim", "step"):
            if key not in edges:
                raise ConfigError(f"registration.edges.{key} missing")


def load(path=None, view=None, overrides=None):
    """Settings from the TOML file and the base view. overrides: {"section.key": value}."""
    path = Path(path) if path else CONFIG
    with open(path, "rb") as handle:
        data = tomllib.load(handle)
    for key, value in (overrides or {}).items():
        section, _, name = key.rpartition(".")
        target = data
        for part in section.split("."):
            target = target.setdefault(part, {})
        target[name] = value
    document = json.loads(Path(view or VIEW).read_text())
    if document.get("schema") != 1 or "base_det" not in document or "seed_view" not in document:
        raise ConfigError("config/cameras/trench.json: schema 1 with base_det and seed_view")
    return Settings(data, document, source=str(path))
