"""Author: Mark. Explicit, confined removal of retired side-camera turret profiles.

Dry run is the default. Stop profile writers before using --apply.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from microscope.turret_calibration import MAX_UPLOAD_BYTES, _decode, validate_profile

PROFILE_NAME = re.compile(r"[0-9a-f]{32}\.json")


class Blocked(ValueError):
    """A path or document cannot be safely classified."""


def _link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _root(value):
    path = Path(os.path.abspath(value))
    if path.name != "turret_profiles":
        raise Blocked("directory_must_be_named_turret_profiles")
    if any(_link(part) for part in (path, *path.parents)):
        raise Blocked("linked_directory")
    if not path.is_dir() or path.resolve(strict=True) != path:
        raise Blocked("not_an_actual_directory")
    return path


def _signature(value):
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_nlink


def _read(path):
    before = path.lstat()
    if _link(path) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise Blocked("linked_or_nonregular_file")
    if before.st_size > MAX_UPLOAD_BYTES:
        raise Blocked("file_too_large")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as source:
        opened = os.fstat(source.fileno())
        if _signature(opened) != _signature(before):
            raise Blocked("file_changed")
        data = source.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES or _signature(path.lstat()) != _signature(before):
        raise Blocked("file_changed")
    return data, (_signature(before), hashlib.sha256(data).hexdigest(), before.st_mode)


def _images(value):
    if isinstance(value, dict):
        return sum(
            1 if key == "preview_jpeg" and isinstance(item, str) else _images(item)
            for key, item in value.items()
        )
    return sum(map(_images, value)) if isinstance(value, list) else 0


def _atomic_clear_selection(path, mode):
    descriptor, temporary = tempfile.mkstemp(
        prefix=".legacy-cleanup-", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(b'{"ever_selected":true,"profile_id":null}\n')
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, stat.S_IMODE(mode))
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def cleanup(profiles_dir, *, apply=False):
    """Return a content-free report; any validation blocker prevents all writes."""
    report = {
        "author": "Mark",
        "mode": "apply" if apply else "dry_run",
        "profiles_dir": str(Path(os.path.abspath(profiles_dir))),
        "candidates": [],
        "preserved": [],
        "blocked": [],
        "deleted": [],
        "selection_cleared": False,
    }
    try:
        directory = _root(profiles_dir)
        names = sorted(path.name for path in directory.iterdir())
    except (OSError, Blocked) as error:
        report["blocked"].append(
            {
                "path": report["profiles_dir"],
                "reason": str(error) if isinstance(error, Blocked) else "directory_unavailable",
            }
        )
        return report
    snapshots = {}
    selection = None
    for name in names:
        path = directory / name
        try:
            if path.is_dir() and not _link(path):
                report["preserved"].append(
                    {"path": str(path), "reason": "subdirectory_outside_scope"}
                )
                continue
            data, snapshot = _read(path)
            snapshots[name] = snapshot
            if name != "selection.json" and PROFILE_NAME.fullmatch(name) is None:
                raise Blocked("unknown_file")
            try:
                value = _decode(data)
            except (ValueError, TypeError):
                raise Blocked("invalid_json") from None
            if name == "selection.json":
                if (
                    not isinstance(value, dict)
                    or set(value) != {"ever_selected", "profile_id"}
                    or value["ever_selected"] is not True
                    or value["profile_id"] is not None
                    and (
                        not isinstance(value["profile_id"], str)
                        or re.fullmatch(r"[0-9a-f]{32}", value["profile_id"]) is None
                    )
                ):
                    raise Blocked("invalid_selection")
                selection = value
                continue
            try:
                validated = validate_profile(value)
            except (ValueError, TypeError, KeyError):
                raise Blocked("invalid_or_unknown_profile") from None
            if validated["profile_id"] != path.stem:
                raise Blocked("profile_id_does_not_match_filename")
            version = value["schema_version"]
            if type(version) is not int or version not in range(1, 8):
                raise Blocked("invalid_or_unknown_profile")
            if version == 7:
                report["preserved"].append({"path": str(path), "reason": "encoder_profile"})
            else:
                report["candidates"].append(
                    {
                        "id": path.stem,
                        "path": str(path),
                        "schema_version": version,
                        "images": _images(value),
                    }
                )
        except (OSError, Blocked) as error:
            report["blocked"].append(
                {
                    "path": str(path),
                    "reason": str(error) if isinstance(error, Blocked) else "file_unavailable",
                }
            )
    report["profiles"] = len(report["candidates"])
    report["images"] = sum(item["images"] for item in report["candidates"])
    if not apply or report["blocked"]:
        return report
    # Recheck every classified file before the first write. Never act on a stale plan.
    try:
        if _root(directory) != directory or names != sorted(
            path.name for path in directory.iterdir()
        ):
            raise Blocked("directory_changed")
        for name, snapshot in snapshots.items():
            if _read(directory / name)[1] != snapshot:
                raise Blocked("file_changed")
        ids = {item["id"] for item in report["candidates"]}
        if selection and selection["profile_id"] in ids:
            _atomic_clear_selection(directory / "selection.json", snapshots["selection.json"][2])
            report["selection_cleared"] = True
        for item in report["candidates"]:
            path = directory / (item["id"] + ".json")
            if path.parent != directory or _read(path)[1] != snapshots[path.name]:
                raise Blocked("file_changed")
            path.unlink()
            report["deleted"].append(
                {"id": item["id"], "path": str(path), "images": item["images"]}
            )
    except (OSError, Blocked) as error:
        report["blocked"].append(
            {
                "path": str(directory),
                "reason": str(error) if isinstance(error, Blocked) else "apply_failed",
            }
        )
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles-dir", required=True, type=Path)
    parser.add_argument("--apply", action="store_true", help="Delete validated legacy profiles.")
    args = parser.parse_args(argv)
    report = cleanup(args.profiles_dir, apply=args.apply)
    print(json.dumps(report, separators=(",", ":"), ensure_ascii=True))
    return 2 if report["blocked"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
