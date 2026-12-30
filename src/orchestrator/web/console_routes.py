"""Lab Console routes."""

import re

from flask import Blueprint, abort, jsonify, render_template, request, send_from_directory

from labkit.errors import ServiceError
from labkit.lease import validate_client

from ..clients import SERVICES
from .workspaces import discover

_ASSET = re.compile(r"[a-z][a-z0-9-]{0,31}\.(js|css|woff2|png|webp)")


def _page():
    """The browser page identity; console sessions are bound to it."""
    value = request.headers.get("X-MG400-Client")
    if value is None:
        raise ServiceError(400, "Send the page identity in X-MG400-Client.")
    return validate_client(value)


def _camera_port():
    """The proxy camera port from X-MG400-Camera-Port, or None without the proxy."""
    value = request.headers.get("X-MG400-Camera-Port", "")
    return value if re.fullmatch(r"[0-9]{4,5}", value) and int(value) <= 65535 else None


def _device(name):
    if name not in SERVICES:
        raise ServiceError(404, "Unknown console device.")
    return name


def _empty():
    if request.get_json() != {}:
        raise ValueError("Expected an empty object.")


def console_blueprints(service, prefix):
    workspaces = discover()

    def console():
        # Resolved per request: some service stubs have no console.
        return service.console

    def touch():
        # An agent page that reads events, history or a description is still active.
        page = request.headers.get("X-MG400-Client")
        if page:
            console().touch(page)

    blueprint = Blueprint("console", __name__, template_folder="templates", url_prefix=prefix)
    static = blueprint.root_path + "/static/console"

    @blueprint.get("/")
    def index():
        return render_template(
            "console.html",
            base_path=prefix,
            commit=getattr(getattr(service, "console", None), "commit", "unknown"),
            workspaces=workspaces,
            camera_port=_camera_port(),
        )

    @blueprint.get("/console-static/<name>")
    def asset(name):
        if not _ASSET.fullmatch(name):
            abort(404)
        return send_from_directory(
            static, name, mimetype="image/webp" if name.endswith(".webp") else None
        )

    @blueprint.get("/api/console/state")
    def state():
        page = request.headers.get("X-MG400-Client")
        page = validate_client(page) if page else None
        service.dashboard.refresh()
        console().refresh_events()
        report = service.dashboard.snapshot()
        report.update(
            console={"commit": console().commit, "demo": service.demo},
            control=console().control(page),
            control_ended=console().control_ended(page) if page else {},
            workspaces=[{"id": item.id, "title": item.title} for item in workspaces],
        )
        return jsonify(report)

    @blueprint.get("/api/console/state/<name>")
    def device_state(name):
        page = request.headers.get("X-MG400-Client")
        page = validate_client(page) if page else None
        fresh = request.args.get("fresh") == "1"
        return jsonify(console().device_state(_device(name), page, fresh=fresh))

    def _history_query(*extra):
        """device, from, to and limit (and extra integer keys) from the query string."""
        args, query = request.args, {}
        if "device" in args:
            device = args["device"]
            query["device"] = device if device == "runs" else _device(device)
        keys = [("from", "start", float), ("to", "end", float), ("limit", "limit", int)]
        for key, name, kind in keys + [(key, key, int) for key in extra]:
            if key in args:
                try:
                    query[name] = kind(args[key])
                except ValueError:
                    raise ValueError(f"Invalid {key} value.") from None
        return query

    @blueprint.get("/api/console/events")
    def events():
        touch()
        console().refresh_events()
        return jsonify(console().event_report(**_history_query("since")))

    @blueprint.get("/api/console/history")
    def history():
        touch()
        return jsonify(states=service.store.device_states(**_history_query()))

    @blueprint.get("/api/console/describe/<name>")
    def describe(name):
        touch()
        return jsonify(console().describe(_device(name)))

    @blueprint.post("/api/console/heartbeat")
    def heartbeat():
        _empty()
        page = _page()
        return jsonify(
            control=console().heartbeat(page), control_ended=console().control_ended(page)
        )

    @blueprint.post("/api/console/control/<name>/take")
    def take(name):
        _empty()
        chips = getattr(service, "chip_transfer", None)
        if chips is not None and _page() == "agent-chip-transfer":
            chips.admit(name, setup=True)
        owner = request.headers.get("X-MG400-Agent-User")
        return jsonify(control=console().take(_device(name), _page(), owner))

    @blueprint.post("/api/console/control/<name>/release")
    def release(name):
        _empty()
        chips = getattr(service, "chip_transfer", None)
        if chips is not None and _page() == "agent-chip-transfer":
            chips.admit(name, setup=True)
        return jsonify(console().release(_device(name), _page()))

    @blueprint.post("/api/console/release-page")
    def release_page():
        _empty()
        return jsonify(results=console().release_all(_page()))

    @blueprint.post("/api/console/release-all")
    def release_all():
        _empty()
        _page()
        chips = getattr(service, "chip_transfer", None)
        if chips is not None:
            chips.cancel("Console control released.")
        return jsonify(results=console().release_all())

    @blueprint.post("/api/console/command/<name>")
    def command(name):
        data = request.get_json()
        if set(data) - {"action", "params"} or "action" not in data:
            raise ValueError("Send action and optional params only.")
        result = console().command(_device(name), _page(), data["action"], data.get("params", {}))
        # A refusal relays the service status, so labctl tells invalid params from a conflict.
        status = (
            result.pop("status", None)
            or {"accepted": 202, "refused": 409, "unknown": 502}[result["outcome"]]
        )
        return jsonify(result), status

    @blueprint.post("/api/console/stop/<name>")
    def stop(name):
        _empty()
        _page()
        return jsonify(console().stop(_device(name)))

    result = [blueprint]
    for item in workspaces:
        if item.register is None:
            continue
        child = Blueprint(
            "console_ws_" + item.id.replace("-", "_"),
            __name__,
            url_prefix=f"{prefix}/api/console/ws/{item.id}",
        )
        item.register(child, service)
        result.append(child)
    return result
