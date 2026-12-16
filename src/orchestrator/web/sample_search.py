"""Human calibration and immutable frame evidence for Sample Search."""

import copy
import re
import threading
from pathlib import Path

from flask import jsonify, request, send_file

from labkit.lease import validate_client
from orchestrator.sample_search.acquisition import LiveAcquisition
from orchestrator.sample_search.profiles import MAX_PROFILE_BYTES, RegistrationProfileStore

_LOCK = threading.Lock()
PROFILE_ROOT = Path("/var/lib/mg400/calibration/sample-search")
EVIDENCE_ROOT = Path("/var/lib/mg400/runs/sample-search")
FIELDS = {
    "capture": {"kind"},
    "autofocus": {"focus_roi"},
    "objective": {"objective"},
    "calibration/point": {"observation_id", "pixel"},
    "calibration/point-edit": {"objective", "id", "pixel"},
    "calibration/point-delete": {"objective", "id"},
    "calibration/fit": {"objective"},
    "offset/center": {"observation_id", "pixel"},
    "offset/record": {"objective"},
    "offset/position-delete": {"objective"},
    "offset/position-edit": {"objective", "position_rotations"},
    "offset/value-edit": {"objective", "reference_objective", "offset_rotations"},
    "offset/pair-delete": {"objective", "index"},
    "profile/objective": {"kind", "objective"},
    "profile/new": {"kind", "name", "objective"},
    "profile/save": {"kind", "name", "as_new", "expected_revision", "objective"},
    "profile/load": {"kind", "id", "objective"},
    "profile/select": {"kind", "id", "objective"},
    "profile/delete": {"kind", "id", "objective"},
    "profile/upload": {"kind", "profile", "objective"},
    "profile/import-legacy": {"kind", "id", "objective"},
    "stop": set(),
}


def get_sample_search(service):
    from orchestrator.sample_search.manager import SampleSearchManager

    with _LOCK:
        manager = getattr(service, "sample_search", None)
        if manager is not None:
            return manager
        demo = bool(getattr(service, "demo", False))
        profile_root, evidence_root = PROFILE_ROOT, EVIDENCE_ROOT
        if demo:
            from orchestrator.sample_search.preview import PreviewAcquisition

            temporary = getattr(service, "temporary", None)
            if temporary is None:
                raise ValueError("The local preview has not started.")
            profile_root = Path(temporary.name) / "calibration" / "sample-search"
            evidence_root = Path(temporary.name) / "runs" / "sample-search"

            def stop_stage(page):
                if page is not None:
                    item = service.console._owned("stage", page)
                    if item is None or not item.adapter.owned(item.adapter.state()):
                        return {"device": "stage", "outcome": "not-owned", "demo": True}
                return service.console.stop("stage")

            adapter = PreviewAcquisition(
                evidence_root,
                stage_reader=lambda: service.console.read("stage", "api/state"),
                stage_stopper=stop_stage,
                stage_owner=lambda page: service.console._owned("stage", page) is not None,
            )
            adapter.stage_mover = LiveAcquisition(
                service, microscope_reader=adapter.microscope
            ).move
        else:
            adapter = LiveAcquisition(service)
        adapter = getattr(service, "sample_search_adapter", None) or adapter
        manager = SampleSearchManager(RegistrationProfileStore(profile_root), adapter, demo=demo)
        manager.evidence_root = evidence_root
        service.sample_search = manager
        return manager


def register(blueprint, service):
    def page():
        return validate_client(request.headers.get("X-MG400-Client"))

    def decorate(value):
        value = copy.deepcopy(value)
        observation = value.get("observation")
        if observation:
            observation["image_url"] = (
                request.path.split("/sample-search", 1)[0]
                + "/sample-search/image/"
                + observation["id"]
            )
        prefix = request.path.split("/sample-search", 1)[0] + "/sample-search/image/"
        for kind in value.get("calibration", {}).values():
            for progress in kind.get("progress", {}).values():
                for row in progress.get("points", []):
                    if re.fullmatch(r"[0-9a-f]{32}", row["observation_id"]):
                        row["image_url"] = prefix + row["observation_id"]
        return value

    @blueprint.before_request
    def upload_limit():
        from .sample_search_matching import UPLOAD_LIMIT

        request.max_content_length = (
            UPLOAD_LIMIT
            if request.path.endswith(
                ("/references/update", "/matching/upload", "/search-profiles/update")
            )
            else 6 * MAX_PROFILE_BYTES + 1024
        )

    from .sample_search_matching import register as register_matching

    register_matching(blueprint, lambda: get_sample_search(service), page)

    from .sample_search_profiles import register as register_search_profiles

    register_search_profiles(blueprint, lambda: get_sample_search(service), page)

    from .sample_search_scan import register as register_scan

    register_scan(blueprint, lambda: get_sample_search(service), page)

    from .sample_search_windows import register as register_windows

    register_windows(blueprint, lambda: get_sample_search(service), page)

    @blueprint.get("/state")
    def state():
        return jsonify(decorate(get_sample_search(service).state(page())))

    @blueprint.get("/image/<identifier>")
    def image(identifier):
        if not re.fullmatch(r"[0-9a-f]{32}", identifier):
            raise ValueError("Unknown captured image.")
        root = get_sample_search(service).evidence_root
        target = root / (identifier + ".png")
        if (
            target.is_symlink()
            or not target.resolve().is_relative_to(root.resolve())
            or not target.is_file()
        ):
            raise ValueError("The captured image is unavailable.")
        return send_file(target, mimetype="image/png", max_age=0)

    @blueprint.get("/profile/<kind>/<identifier>")
    def download(kind, identifier):
        page()
        manager = get_sample_search(service)
        if kind not in manager.stores:
            raise ValueError("Choose XY calibration or lens offsets.")
        return jsonify(manager.stores[kind].export(identifier))

    def action(name):
        data = request.get_json()
        if not isinstance(data, dict) or set(data) - FIELDS[name]:
            raise ValueError("Send only the supported Sample Search fields.")
        client = page()
        manager = get_sample_search(service)
        if name == "stop":
            outcomes = manager.stop()["stop_results"]
            return jsonify(
                {
                    **decorate(manager.state(client)),
                    "stop": {row["device"]: row for row in outcomes},
                }
            )
        if name in {"capture", "autofocus", "objective", "offset/center"}:
            manager.start(client, name, data)
            return jsonify(decorate(manager.state(client))), 202
        return jsonify(decorate(manager.mutate(client, name, data)))

    for name in FIELDS:
        blueprint.add_url_rule(
            "/" + name,
            endpoint=name.replace("/", "_"),
            view_func=lambda name=name: action(name),
            methods=["POST"],
        )
