"""Sample Transfer routes use the existing Console page identity."""

import json
import sqlite3

from flask import Response, jsonify, request

from labkit.errors import ServiceError
from labkit.lease import validate_client
from orchestrator.transfer_profiles import MAX_PROFILE_BYTES
from orchestrator.web.account import _origin
from orchestrator.web.chip_transfer import get_transfer
from orchestrator.web.sample_transfer import get_sample_transfer

from . import Workspace


def register(blueprint, service):
    def page():
        return validate_client(request.headers.get("X-MG400-Client"))

    @blueprint.get("/chip/state")
    def chip_state():
        return jsonify(get_transfer(service).state(page())), {"Cache-Control": "no-store"}

    def history_call(method, *args, **kwargs):
        history = get_transfer(service).recovery.history
        if history is None:
            raise ServiceError(503, "Chip Transfer history unavailable.")
        try:
            return getattr(history, method)(*args, **kwargs)
        except ValueError as exc:
            raise ServiceError(400, str(exc)) from exc
        except (OSError, sqlite3.Error, OverflowError) as exc:
            raise ServiceError(503, "Cannot access the Chip Transfer log.") from exc

    @blueprint.get("/chip/history")
    @blueprint.get("/chip/history.<fmt>")
    def chip_history(fmt=None):
        allowed = {"days", "handler", "code", "status", "outcome", "limit", "offset"}
        if set(request.args) - allowed or fmt not in (None, "csv", "json"):
            raise ServiceError(400, "Invalid Chip Transfer history filter.")
        headers = {"Cache-Control": "no-store"}
        if fmt is None:
            return jsonify(history_call("report", **request.args)), headers
        headers["Content-Disposition"] = f'attachment; filename="chip-transfer-errors.{fmt}"'
        return Response(
            history_call("export", fmt, **request.args),
            headers=headers,
            mimetype="text/csv" if fmt == "csv" else "application/json",
        )

    @blueprint.get("/chip/history/<int:identifier>/image")
    def chip_evidence(identifier):
        data = history_call("image", identifier)
        if not data:
            raise ServiceError(404, "Image unavailable.")
        return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

    @blueprint.post("/chip/history/<code>")
    def chip_notes(code):
        page()
        request.max_content_length = 16384
        data = request.get_json(silent=True)
        if code == "clear-images" and data == {}:
            return jsonify(ok=True, removed=history_call("clear_images"))
        if not isinstance(data, dict) or set(data) != {"status", "notes"}:
            raise ServiceError(400, "Supply the patch status and notes.")
        history_call("update", code, data["status"], data["notes"])
        return jsonify(ok=True)

    @blueprint.get("/chip/frame/<identifier>")
    def chip_frame(identifier):
        manager = get_transfer(service)
        with manager.lock:
            if manager.previous_frame and manager.previous_frame["id"] == identifier:
                return Response(
                    manager.previous_image,
                    mimetype="image/jpeg",
                    headers={"Cache-Control": "no-store"},
                )
            if not manager.frame or manager.frame["id"] != identifier:
                raise ServiceError(404, "The transfer image changed. Refresh the panel.")
            return Response(
                manager.image, mimetype="image/jpeg", headers={"Cache-Control": "no-store"}
            )

    @blueprint.post("/chip/<action>")
    def chip_action(action):
        manager = get_transfer(service)
        if action == "stop":
            manager.cancel("Stopped by operator.")
            return jsonify(stopping=True)
        allowed = {
            "take": set(),
            "release": set(),
            "heartbeat": {"detach"},
            "recovery": {"enabled"},
            "reset": set(),
            "record": set(),
            "tray": set(),
            "inspect": set(),
            "prepare": {"revision"},
            "start": {"direction", "frame", "selection", "revision"},
            "resume": {"revision"},
        }
        data = request.get_json(silent=True)
        if action not in allowed or not isinstance(data, dict) or set(data) - allowed[action]:
            raise ServiceError(400, "Invalid Chip Transfer request.")
        client = page()
        if action == "heartbeat":
            # A page with no open socket has no background binding to remove.
            if data.get("detach") is True:
                return jsonify(ok=True)
            if data:
                raise ServiceError(400, "Invalid Chip Transfer heartbeat.")
            generation = manager.action(
                client,
                action,
                data,
                _origin(),
                heartbeat_generation=request.environ.get("mg400.chip_generation"),
            )
            return jsonify(ok=True, generation=generation)
        manager.action(client, action, data, _origin())
        return jsonify(manager.state(client))

    @blueprint.before_app_request
    def upload_limit():
        if request.endpoint == blueprint.name + ".profile_upload":
            request.max_content_length = 6 * MAX_PROFILE_BYTES + 1024

    @blueprint.get("/state")
    def state():
        return jsonify(get_sample_transfer(service).state(page()))

    @blueprint.get("/profile/<identifier>")
    def download(identifier):
        page()
        payload = json.dumps(
            get_sample_transfer(service).store.export(identifier), ensure_ascii=False
        )
        return Response(
            payload,
            mimetype="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="sample-transfer-{identifier}.json"',
                "Cache-Control": "no-store",
            },
        )

    def action(name, allowed):
        data = request.get_json()
        if not isinstance(data, dict) or set(data) - allowed:
            raise ValueError("Send the supported Sample Transfer fields as a JSON object.")
        current = page()
        manager = get_sample_transfer(service)
        if name == "stop":
            outcome = manager.stop()
            return jsonify({**manager.state(current), "stop": outcome})
        if name == "move":
            return jsonify(manager.start(current, data.get("target"))), 202
        if name == "stage/move":
            return jsonify(manager.start_stage(current, data.get("target"))), 202
        if name == "position/move":
            return jsonify(manager.start_position(current, data.get("name"))), 202
        if name == "jog":
            return jsonify(manager.jog(current, data.get("motor"), data.get("direction"))), 202
        if name == "measure":
            return jsonify(manager.measure(current))
        return jsonify(manager.mutate(current, name, data))

    fields = {
        "measure": set(),
        "profile/new": {"name"},
        "record": {"name"},
        "endpoint/record": {"target"},
        "endpoint/delete": {"target"},
        "position/delete": {"name"},
        "position/move": {"name"},
        "profile/save": {"name"},
        "profile/select": {"id"},
        "profile/load": {"id"},
        "profile/delete": {"id"},
        "profile/upload": {"profile"},
        "move": {"target"},
        "stage/move": {"target"},
        "jog": {"motor", "direction"},
        "stop": set(),
    }
    for name, allowed in fields.items():
        blueprint.add_url_rule(
            "/" + name,
            endpoint=name.replace("/", "_"),
            view_func=lambda name=name, allowed=allowed: action(name, allowed),
            methods=["POST"],
        )


WORKSPACE = Workspace(
    id="sample-transfer",
    order=50,
    title={"en": "Sample Transfer", "zh": "样品转移"},
    register=register,
)
