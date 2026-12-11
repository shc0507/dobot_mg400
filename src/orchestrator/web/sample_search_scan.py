"""Human controls and saved evidence for linked objective searches."""

import copy
import hashlib
import re
import threading

from flask import Response, jsonify, request, send_file

from .sample_search_matching import fields
from .sample_search_profiles import get_search_profiles

LOCK = threading.Lock()
START_FIELDS = {
    "reference_id",
    "reference_revision",
    "window_profile_id",
    "window_profile_revision",
    "step_px",
    "max_seconds",
    "initial_autofocus",
    "confidence_threshold",
    "objective",
    "parent_run_id",
    "search_method",
}
REQUIRED_FIELDS = {
    "reference_id",
    "reference_revision",
}


def scan_fields(allowed, required=()):
    data = fields(allowed, set(required))
    objective = data.get("objective", "5x")
    if objective not in ("5x", "20x", "50x"):
        raise ValueError("Choose the 5x, 20x, or 50x automatic search.")
    required_window = (
        {"parent_run_id"}
        if objective in ("20x", "50x")
        else {"window_profile_id", "window_profile_revision"}
    )
    if required_window - data.keys():
        raise ValueError(
            "Send the saved window identity for 5x, or the completed parent for 20x or 50x."
        )
    return data


def get_scan(manager):
    from orchestrator.sample_search.scan import ScanManager

    with LOCK:
        if not hasattr(manager, "scan"):
            manager.scan = ScanManager(
                manager, manager.evidence_root / "scans", get_search_profiles(manager)
            )
        return manager.scan


def register(blueprint, get_manager, page):
    def scanner():
        return get_scan(get_manager())

    def decorate(value):
        value = copy.deepcopy(value)
        for lens, objective_run in value.get("runs_by_objective", {}).items():
            value["runs_by_objective"][lens] = decorate({"run": objective_run}).get("run")
        prefix = request.path.split("/sample-search", 1)[0] + "/sample-search/scan/artifact/"
        for item in value.get("history", []):
            if re.fullmatch(r"[0-9a-f]{32}", item.get("id", "")):
                item["report_url"] = prefix + item["id"] + "/report.json"
        run = value.get("run")
        if not run:
            return value
        identifier = run.get("id", "")
        if not re.fullmatch(r"[0-9a-f]{32}", identifier):
            return value
        base = prefix + identifier
        run["artifact_base"] = base
        run["report_url"] = base + "/report.json"
        observation = run.get("latest_observation")
        if observation and re.fullmatch(r"[0-9a-f]{32}", observation.get("id", "")):
            observation["image_url"] = base + "/" + observation["id"] + ".png"
        alignment = run.get("alignment") or {}
        for item in (
            alignment.get("initial_observation"),
            alignment.get("initial_view"),
            (alignment.get("review") or {}).get("observation"),
        ):
            if item and re.fullmatch(r"[0-9a-f]{32}\.png", item.get("artifact", "")):
                item["image_url"] = base + "/" + item["artifact"]
        for tile in run.get("tiles", []):
            artifact = tile.get("artifact", "")
            if re.fullmatch(r"[0-9a-f]{32}\.png", artifact):
                tile["image_url"] = base + "/" + artifact
        preview_base = prefix.replace("/artifact/", "/thumbnail/") + identifier
        for item in [
            *run.get("top_candidates", []),
            (run.get("selection") or {}).get("candidate", {}),
            run.get("winning_view") or {},
            (run.get("target_choice") or {}).get("view") or {},
        ]:
            artifact = item.get("artifact", "")
            if re.fullmatch(r"[0-9a-f]{32}\.png", artifact):
                item["image_url"] = base + "/" + artifact
                item["thumbnail_url"] = preview_base + "/" + artifact
        for item in run.get("observations", []):
            artifact = item.get("artifact", "")
            if re.fullmatch(r"[0-9a-f]{32}\.png", artifact):
                item["image_url"] = base + "/" + artifact
        return value

    @blueprint.get("/scan/state", endpoint="scan_state")
    def state():
        return jsonify(decorate(scanner().state(page())))

    @blueprint.get("/scan/history", endpoint="scan_history")
    def history():
        page()
        return jsonify(runs=decorate({"history": scanner().history()})["history"])

    @blueprint.get("/scan/artifact/<identifier>/<path:name>", endpoint="scan_artifact")
    def artifact(identifier, name):
        scan = scanner()
        if name == "report.json":
            return jsonify(scan.records.load(identifier))
        target = scan.artifact(identifier, name)
        return send_file(
            target,
            mimetype="image/png",
            max_age=0,
        )

    @blueprint.get("/scan/thumbnail/<identifier>/<name>", endpoint="scan_thumbnail")
    def thumbnail(identifier, name):
        payload = scanner().records.thumbnail(identifier, name)
        response = Response(payload, mimetype="image/jpeg")
        response.set_etag(hashlib.sha256(payload).hexdigest())
        response.cache_control.private = True
        response.cache_control.max_age = 3600
        return response.make_conditional(request)

    @blueprint.post("/scan/start", endpoint="scan_start")
    def start():
        data = scan_fields(START_FIELDS, REQUIRED_FIELDS)
        client = page()
        scan = scanner()
        scan.start(client, data)
        return jsonify(decorate(scan.state(client))), 202

    @blueprint.post("/scan/center-candidate", endpoint="scan_center_candidate")
    def center_candidate():
        data = fields({"id", "observation_id"}, {"id", "observation_id"})
        return jsonify(decorate(scanner().center_candidate(page(), data))), 202

    @blueprint.post("/scan/center-5x", endpoint="scan_center_5x")
    def center_5x():
        required = {"id", "objective", "offset_profile_id", "offset_profile_revision"}
        data = fields(required, required)
        return jsonify(decorate(scanner().center_5x(page(), data))), 202

    @blueprint.post("/scan/center-parent", endpoint="scan_center_parent")
    def center_parent():
        required = {"id", "objective", "offset_profile_id", "offset_profile_revision"}
        data = fields(required, required)
        return jsonify(decorate(scanner().center_parent(page(), data))), 202

    @blueprint.post("/scan/plan", endpoint="scan_plan")
    def plan():
        data = scan_fields(
            {
                "window_profile_id",
                "window_profile_revision",
                "step_px",
                "objective",
                "parent_run_id",
                "search_method",
            },
            set(),
        )
        return jsonify(scanner().plan(page(), data))

    @blueprint.post("/scan/pause", endpoint="scan_pause")
    def pause():
        data = fields({"id"}, {"id"})
        client = page()
        scan = scanner()
        scan.pause(client, data["id"])
        return jsonify(decorate(scan.state(client))), 202

    @blueprint.post("/scan/resume", endpoint="scan_resume")
    def resume():
        data = fields({"id"}, {"id"})
        client = page()
        scan = scanner()
        scan.resume(client, data["id"])
        return jsonify(decorate(scan.state(client))), 202

    @blueprint.post("/scan/clear", endpoint="scan_clear")
    def clear():
        data = fields({"id"}, {"id"})
        client = page()
        scan = scanner()
        return jsonify(decorate(scan.clear(client, data["id"])))

    @blueprint.post("/scan/fault-statistics/reset", endpoint="scan_fault_statistics_reset")
    def reset_fault_statistics():
        fields(set())
        client = page()
        scan = scanner()
        scan.reset_fault_statistics(client)
        return jsonify(decorate(scan.state(client)))

    @blueprint.post("/scan/stop", endpoint="scan_stop")
    def stop():
        fields(set())
        client = page()
        manager = get_manager()
        outcomes = manager.stop()["stop_results"]
        return jsonify(
            **decorate(get_scan(manager).state(client)),
            stop={row["device"]: row for row in outcomes},
        )
