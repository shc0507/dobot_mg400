"""Human reference-image management and no-motion matching routes."""

import base64
import binascii
import copy
import re
import threading

from flask import jsonify, request, send_file

from labkit.errors import ServiceError
from orchestrator.sample_search.match_jobs import MatchJobs, safe_path
from orchestrator.sample_search.reference_sets import (
    MAX_IMAGE_BYTES,
    ReferenceRevisionConflict,
    ReferenceSetStore,
)

LOCK = threading.Lock()
UPLOAD_LIMIT = 4 * ((MAX_IMAGE_BYTES + 2) // 3) + 128 * 1024


def image_bytes(value):
    if not isinstance(value, str) or len(value) > UPLOAD_LIMIT:
        raise ValueError("Choose a PNG or JPEG image no larger than 20 MiB.")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("The image upload is invalid. Select the file again.") from error


def fields(allowed, required=()):
    data = request.get_json()
    if not isinstance(data, dict) or set(data) - set(allowed) or set(required) - set(data):
        raise ValueError("Send only the supported image matching fields.")
    return data


def get_matching(manager):
    """Share the saved reference store without starting an image job."""
    with LOCK:
        if not hasattr(manager, "matching"):
            references = ReferenceSetStore(manager.store.root / "references")
            manager.matching = MatchJobs(manager.evidence_root / "matching", references)
        return manager.matching


def register(blueprint, get_manager, page):
    def workbench():
        return get_matching(get_manager())

    def prefix():
        return request.path.split("/sample-search", 1)[0] + "/sample-search"

    def decorate_set(value):
        value = copy.deepcopy(value)
        for lens in value["lenses"].values():
            lens["image_url"] = prefix() + "/reference-image/" + lens["image_id"]
        return value

    def decorate(value):
        value = copy.deepcopy(value)
        if value.get("test_image"):
            value["test_image"]["image_url"] = (
                prefix() + "/matching-image/" + value["test_image"]["image_id"]
            )
        operation = value.get("operation", {})
        if operation.get("id"):
            base = prefix() + "/matching-artifact/" + operation["id"]
            operation["reference"]["lens"]["image_url"] = base + "/reference.png"
            operation["test_image"]["image_url"] = base + "/test.png"
            if operation["status"] not in {"idle", "running"}:
                operation["report_url"] = base + "/report.json"
        return value

    @blueprint.record_once
    def install_upload_limit(setup):
        # The main app validates JSON before blueprint hooks. Raise the limit only
        # for these two image routes, before any handler can parse their bodies.
        paths = {
            setup.url_prefix + "/references/update",
            setup.url_prefix + "/matching/upload",
        }

        def limit():
            if request.method == "POST" and request.path in paths:
                request.max_content_length = UPLOAD_LIMIT

        setup.app.before_request_funcs.setdefault(None, []).insert(0, limit)

    @blueprint.get("/references", endpoint="matching_references")
    def references():
        page()
        return jsonify(sets=[decorate_set(value) for value in workbench().references.list()])

    @blueprint.post("/references/create", endpoint="matching_reference_create")
    def create():
        page()
        data = fields({"name", "chip_id"})
        data.setdefault("name", "")
        return jsonify(set=decorate_set(workbench().references.create(**data)))

    @blueprint.post("/references/update", endpoint="matching_reference_update")
    def update():
        page()
        data = fields(
            {
                "id",
                "expected_revision",
                "name",
                "chip_id",
                "objective",
                "image_base64",
                "anchor",
                "roi",
                "exclusions",
            },
            {"id", "expected_revision"},
        )
        identifier, revision = data.pop("id"), data.pop("expected_revision")
        if "image_base64" in data:
            data["image"] = image_bytes(data.pop("image_base64"))
        try:
            value = workbench().references.update(identifier, revision, **data)
        except ReferenceRevisionConflict as error:
            raise ServiceError(409, str(error)) from error
        except FileNotFoundError as error:
            raise ServiceError(404, "The reference set no longer exists.") from error
        return jsonify(set=decorate_set(value))

    @blueprint.post("/references/delete", endpoint="matching_reference_delete")
    def delete():
        page()
        data = fields({"id", "expected_revision"}, {"id", "expected_revision"})
        try:
            workbench().references.delete(data["id"], data["expected_revision"])
        except ReferenceRevisionConflict as error:
            raise ServiceError(409, str(error)) from error
        except FileNotFoundError as error:
            raise ServiceError(404, "The reference set no longer exists.") from error
        return jsonify(deleted=True)

    @blueprint.get("/reference-image/<identifier>", endpoint="matching_reference_image")
    def reference_image(identifier):
        try:
            path = workbench().references.image_path(identifier)
        except FileNotFoundError as error:
            raise ServiceError(404, "The reference image no longer exists.") from error
        return send_file(path, mimetype="image/png", max_age=0)

    @blueprint.post("/matching/upload", endpoint="matching_upload")
    def upload():
        client = page()
        data = fields({"image_base64"}, {"image_base64"})
        image = workbench().upload(client, image_bytes(data["image_base64"]))
        return jsonify(decorate({"test_image": image})["test_image"])

    @blueprint.get("/matching/state", endpoint="matching_state")
    def state():
        return jsonify(decorate(workbench().state(page())))

    @blueprint.post("/matching/start", endpoint="matching_start")
    def start():
        client = page()
        data = fields(
            {
                "reference_id",
                "reference_revision",
                "objective",
                "image_id",
                "observation_id",
                "confidence_threshold",
            },
            {"reference_id", "reference_revision", "objective"},
        )
        if ("image_id" in data) == ("observation_id" in data):
            raise ValueError("Choose either an uploaded test image or a captured raw frame.")
        observation, path = None, None
        if "observation_id" in data:
            identifier = data["observation_id"]
            if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier):
                raise ValueError("Choose a raw frame captured in this Console page.")
            manager = get_manager()
            with manager.lock:
                observation = copy.deepcopy(manager._session(client)["captures"].get(identifier))
            if not isinstance(observation, dict) or observation.get("id") != identifier:
                raise ValueError("Choose a retained raw frame captured in this Console page.")
            path = safe_path(manager.evidence_root, observation["id"], ".png")
            if path.is_symlink() or not path.is_file():
                raise ValueError("The captured image is unavailable. Capture again.")
        return jsonify(decorate(workbench().start(client, data, observation, path))), 202

    @blueprint.post("/matching/cancel", endpoint="matching_cancel")
    def cancel():
        client = page()
        fields(set())
        workbench().cancel(client)
        return jsonify(decorate(workbench().state(client)))

    @blueprint.get("/matching-image/<identifier>", endpoint="matching_test_image")
    def test_image(identifier):
        return send_file(workbench().input_path(identifier), mimetype="image/png", max_age=0)

    @blueprint.get("/matching-artifact/<identifier>/<name>", endpoint="matching_artifact")
    def artifact(identifier, name):
        path = workbench().artifact(identifier, name)
        return send_file(
            path, mimetype="application/json" if name.endswith(".json") else "image/png", max_age=0
        )
