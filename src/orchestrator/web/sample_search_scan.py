"""Human controls and saved evidence for the automatic 5x search."""

import copy
import hashlib
import re
import threading

from flask import Response, jsonify, request, send_file

from .sample_search_matching import fields, get_matching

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
}
REQUIRED_FIELDS = {
    "reference_id",
    "reference_revision",
    "window_profile_id",
    "window_profile_revision",
}


def get_scan(manager):
    from orchestrator.sample_search.scan import ScanManager

    with LOCK:
        if not hasattr(manager, "scan"):
            manager.scan = ScanManager(
                manager, manager.evidence_root / "scans", get_matching(manager).references
            )
        return manager.scan


def register(blueprint, get_manager, page):
    def scanner():
        return get_scan(get_manager())

    def decorate(value):
        value = copy.deepcopy(value)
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
        for tile in run.get("tiles", []):
            artifact = tile.get("artifact", "")
            if re.fullmatch(r"[0-9a-f]{32}\.png", artifact):
                tile["image_url"] = base + "/" + artifact
        preview_base = prefix.replace("/artifact/", "/thumbnail/") + identifier
        for item in [
            *run.get("top_candidates", []),
            (run.get("selection") or {}).get("candidate", {}),
            run.get("winning_view") or {},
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
        data = fields(START_FIELDS, REQUIRED_FIELDS)
        client = page()
        scan = scanner()
        scan.start(client, data)
        return jsonify(decorate(scan.state(client))), 202

    @blueprint.post("/scan/plan", endpoint="scan_plan")
    def plan():
        data = fields(
            {"window_profile_id", "window_profile_revision", "step_px"},
            {"window_profile_id", "window_profile_revision"},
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
