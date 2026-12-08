"""Human-only profile management for the manually defined 5x search rectangle."""

from flask import jsonify, request

from orchestrator.sample_search.window_calibration import WindowCalibration

FIELDS = {
    "new": ({"name"}, set()),
    "load": ({"id"}, {"id"}),
    "save": ({"name", "as_new", "expected_revision"}, set()),
    "upload": ({"profile"}, {"profile"}),
    "delete": ({"id"}, {"id"}),
    "select": ({"id"}, {"id"}),
    "corner": ({"slot"}, {"slot"}),
    "corner-delete": ({"slot"}, {"slot"}),
}


def register(blueprint, get_manager, page):
    def human():
        client = page()
        if client.startswith("agent-") or request.headers.get("Authorization"):
            raise ValueError("Search-window calibration is managed by a human operator.")
        return client

    def calibration():
        owner = get_manager()
        with owner.lock:
            if not hasattr(owner, "window_calibration"):
                owner.window_calibration = WindowCalibration(owner)
            return owner.window_calibration

    @blueprint.get("/windows/state", endpoint="window_state")
    def state():
        return jsonify(calibration().state(human()))

    @blueprint.get("/windows/profile/<identifier>", endpoint="window_export")
    def export(identifier):
        human()
        return jsonify(calibration().store.export(identifier))

    def action(name):
        client = human()
        data = request.get_json()
        allowed, required = FIELDS[name]
        if not isinstance(data, dict) or set(data) - allowed or required - set(data):
            raise ValueError("Send only the supported search-window fields.")
        return jsonify(calibration().mutate(client, name, data))

    for name in FIELDS:
        blueprint.add_url_rule(
            "/windows/" + name,
            endpoint="window_" + name.replace("-", "_"),
            view_func=lambda name=name: action(name),
            methods=["POST"],
        )
