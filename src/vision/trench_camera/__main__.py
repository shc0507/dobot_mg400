"""View maintenance of the trench camera on saved raw frames. No camera or device access.

    uv run python -m vision.trench_camera status
    uv run python -m vision.trench_camera check FRAME_raw.jpg
    uv run python -m vision.trench_camera recalibrate FRAME_raw.jpg [--force]
    uv run python -m vision.trench_camera rollback [NAME]

FRAME_raw.jpg: a raw camera4 frame of a chip transfer run (t_<tag>_raw.jpg), taken with the stage
out and the arm at PARK. The last stdout line is 1 JSON object. Exit codes: 0 done, 1 refused,
3 the camera moved or the view does not fit.
"""

import argparse
import json
import sys

import cv2

from . import config, view
from .camera import AssetMissing, load_base


def _frame(path, size):
    image = cv2.imread(path)
    if image is None:
        raise SystemExit(json.dumps({"ok": False, "why": f"cannot read {path}"}))
    if (image.shape[1], image.shape[0]) != tuple(size):
        image = cv2.resize(image, tuple(size), interpolation=cv2.INTER_CUBIC)
    return image


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m vision.trench_camera", description=__doc__)
    parser.add_argument("cmd", choices=("status", "check", "recalibrate", "rollback"))
    parser.add_argument("arg", nargs="?", help="check/recalibrate: raw frame; rollback: name")
    parser.add_argument("--force", action="store_true", help="recalibrate when the check is ok")
    parser.add_argument("--config", default=None, help="settings file (default: the repository's)")
    a = parser.parse_args(argv)
    s = config.load(a.config)
    store = view.ViewStore(s.paths["state_dir"], s.seed_h)
    if a.cmd == "status":
        print(json.dumps({"ok": True, "view": store.load(), "archive": store.names()}))
        return 0
    if a.cmd == "rollback":
        try:
            name = store.rollback(a.arg)
        except KeyError as error:
            print(json.dumps({"ok": False, "why": str(error), "archive": store.names()}))
            return 1
        print(json.dumps({"ok": True, "restored": name}))
        return 0
    if not a.arg:
        parser.error(f"{a.cmd} needs a raw frame")
    try:
        base = load_base(s.paths["base_frame"], s.base_view.get("base_frame_sha256"))
    except AssetMissing as error:
        print(json.dumps({"ok": False, "why": str(error)}))
        return 1
    frame = _frame(a.arg, s.camera["size"])
    r = view.check_frame(frame, base, store.load()["H"], s)
    out = {k: v for k, v in r.items() if k != "H"}
    if r["verdict"] in ("no_fit", "moved"):
        print(json.dumps({"ok": False, "recalibrated": False, **out}))
        return 3
    if a.cmd == "check" or (r["verdict"] == "ok" and not a.force):
        print(json.dumps({"ok": True, "recalibrated": False, **out}))
        return 0
    current, name = store.apply(r, f"recalibrate ({a.arg})")
    print(json.dumps({"ok": True, "recalibrated": True, "archived_previous": name, **out}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
