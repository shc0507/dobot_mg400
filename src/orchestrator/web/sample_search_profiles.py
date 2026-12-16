"""Human-managed search targets, isolated from calibration Test Images."""

import copy
import threading

from flask import jsonify, request, send_file

from labkit.errors import ServiceError
from orchestrator.sample_search.reference_sets import ReferenceRevisionConflict
from orchestrator.sample_search.search_image_profiles import SearchImageProfileStore

from .sample_search_matching import UPLOAD_LIMIT, fields, image_bytes

LOCK = threading.Lock()


def get_search_profiles(manager):
    """Return only operation image profiles; never use calibration references."""
    with LOCK:
        if not hasattr(manager, "search_profiles"):
            manager.search_profiles = SearchImageProfileStore(manager.store.root / "search-images")
        return manager.search_profiles


def register(blueprint, get_manager, page):
    def store():
        return get_search_profiles(get_manager())

    def decorate(value):
        value = copy.deepcopy(value)
        prefix = request.path.split("/sample-search", 1)[0] + "/sample-search"
        for lens in value["lenses"].values():
            lens["image_url"] = prefix + "/search-profiles/image/" + lens["image_id"]
        return value

    def change(callback):
        try:
            return callback()
        except ReferenceRevisionConflict as error:
            raise ServiceError(
                409, "The search image profile changed. Reload it before saving."
            ) from error
        except FileNotFoundError as error:
            raise ServiceError(
                404, "The search image profile or image no longer exists."
            ) from error

    @blueprint.record_once
    def install_upload_limit(setup):
        path = setup.url_prefix + "/search-profiles/update"

        def limit():
            if request.method == "POST" and request.path == path:
                request.max_content_length = UPLOAD_LIMIT

        setup.app.before_request_funcs.setdefault(None, []).insert(0, limit)

    @blueprint.get("/search-profiles", endpoint="search_image_profiles")
    def profiles():
        page()
        return jsonify(sets=[decorate(value) for value in store().list()])

    @blueprint.post("/search-profiles/create", endpoint="search_image_profile_create")
    def create():
        page()
        data = fields({"name", "chip_id"})
        return jsonify(set=decorate(store().create(**data)))

    @blueprint.post("/search-profiles/update", endpoint="search_image_profile_update")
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
                "remove_image",
            },
            {"id", "expected_revision"},
        )
        identifier, revision = data.pop("id"), data.pop("expected_revision")
        if "image_base64" in data:
            data["image"] = image_bytes(data.pop("image_base64"))
        return jsonify(set=decorate(change(lambda: store().update(identifier, revision, **data))))

    @blueprint.post("/search-profiles/copy", endpoint="search_image_profile_copy")
    def duplicate():
        page()
        data = fields({"id", "expected_revision", "name"}, {"id", "expected_revision"})
        identifier, revision = data.pop("id"), data.pop("expected_revision")
        return jsonify(set=decorate(change(lambda: store().copy(identifier, revision, **data))))

    @blueprint.post("/search-profiles/delete", endpoint="search_image_profile_delete")
    def delete():
        page()
        data = fields({"id", "expected_revision"}, {"id", "expected_revision"})
        change(lambda: store().delete(data["id"], data["expected_revision"]))
        return jsonify(deleted=True)

    @blueprint.get("/search-profiles/image/<identifier>", endpoint="search_image_profile_image")
    def image(identifier):
        path = change(lambda: store().image_path(identifier))
        return send_file(path, mimetype="image/png", max_age=0)
