"""Search-profile routes manage operation targets without hardware commands."""

import base64

import pytest
from PIL import PngImagePlugin
from test_console_sample_search import BASE, HEADERS, adapter, post
from test_console_sample_search import client as client
from test_console_sample_search_matching import rig as rig
from test_sample_search_references import image_bytes

from orchestrator.web.sample_search_matching import get_matching
from orchestrator.web.sample_search_profiles import get_search_profiles


def upload(client, profile, objective="5x", **extra):
    return post(
        client,
        "search-profiles/update",
        {
            "id": profile["id"],
            "expected_revision": profile["revision"],
            "objective": objective,
            "image_base64": base64.b64encode(image_bytes()).decode(),
            **extra,
        },
    )["set"]


def test_search_profile_routes_persist_three_images_copy_rename_and_remove(client, monkeypatch):
    device = adapter(client)

    def unexpected(*args, **kwargs):
        pytest.fail("Image profile management must not command or capture equipment.")

    for method in ("command", "move", "capture"):
        monkeypatch.setattr(device, method, unexpected)
    value = post(client, "search-profiles/create")["set"]
    assert value["name"].startswith("Search Images ")
    for objective in ("5x", "20x", "50x"):
        value = upload(client, value, objective)
    duplicate = post(
        client, "search-profiles/copy", {"id": value["id"], "expected_revision": value["revision"]}
    )["set"]
    assert duplicate["id"] != value["id"] and duplicate["lenses"] == value["lenses"]
    renamed = post(
        client,
        "search-profiles/update",
        {"id": value["id"], "expected_revision": value["revision"], "name": "Chip A target"},
    )["set"]
    assert renamed["name"] == "Chip A target"
    changed = post(
        client,
        "search-profiles/update",
        {
            "id": renamed["id"],
            "expected_revision": renamed["revision"],
            "objective": "20x",
            "remove_image": True,
        },
    )["set"]
    assert set(changed["lenses"]) == {"5x", "50x"}
    response = client.get(duplicate["lenses"]["20x"]["image_url"])
    assert response.status_code == 200 and response.mimetype == "image/png"
    response.close()
    listed = client.get(BASE + "/search-profiles", headers=HEADERS).get_json()["sets"]
    assert {row["id"] for row in listed} == {changed["id"], duplicate["id"]}
    for profile in (changed, duplicate):
        post(
            client,
            "search-profiles/delete",
            {"id": profile["id"], "expected_revision": profile["revision"]},
        )
    assert client.get(duplicate["lenses"]["20x"]["image_url"]).status_code == 404


def test_operation_and_calibration_image_routes_cannot_load_each_others_assets(client):
    test_images = post(client, "references/create")["set"]
    test_images = post(
        client,
        "references/update",
        {
            "id": test_images["id"],
            "expected_revision": test_images["revision"],
            "objective": "5x",
            "image_base64": base64.b64encode(image_bytes()).decode(),
        },
    )["set"]
    operation = upload(client, post(client, "search-profiles/create")["set"])
    assert client.get(BASE + "/search-profiles", headers=HEADERS).get_json()["sets"] == [operation]
    assert client.get(BASE + "/references", headers=HEADERS).get_json()["sets"] == [test_images]
    assert (
        client.get(
            BASE + "/search-profiles/image/" + test_images["lenses"]["5x"]["image_id"]
        ).status_code
        == 404
    )
    assert (
        client.get(BASE + "/reference-image/" + operation["lenses"]["5x"]["image_id"]).status_code
        == 404
    )
    owner = client.application.extensions["preview_service"].sample_search
    assert get_search_profiles(owner).root != get_matching(owner).references.root


def test_operation_profile_revision_and_missing_id_errors_are_explicit(client):
    value = post(client, "search-profiles/create")["set"]
    changed = upload(client, value)
    for route in ("update", "copy", "delete"):
        stale = client.post(
            BASE + "/search-profiles/" + route,
            headers=HEADERS,
            json={"id": value["id"], "expected_revision": value["revision"]},
        )
        assert stale.status_code == 409
    missing = client.post(
        BASE + "/search-profiles/delete",
        headers=HEADERS,
        json={"id": "f" * 32, "expected_revision": changed["revision"]},
    )
    assert missing.status_code == 404


@pytest.mark.parametrize(
    "route,payload",
    [
        ("create", {"unsupported": True}),
        ("update", {"id": "../outside", "expected_revision": "a" * 32}),
        ("copy", {"id": "a" * 32}),
        ("delete", []),
    ],
)
def test_bad_profile_requests_are_rejected(client, route, payload):
    assert (
        client.post(BASE + "/search-profiles/" + route, headers=HEADERS, json=payload).status_code
        == 400
    )


def test_production_search_image_upload_passes_scoped_early_json_limit(rig):
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("large", "x" * 70_000)
    value = rig.client.post(BASE + "/search-profiles/create", headers=HEADERS, json={}).get_json()[
        "set"
    ]
    response = rig.client.post(
        BASE + "/search-profiles/update",
        headers=HEADERS,
        json={
            "id": value["id"],
            "expected_revision": value["revision"],
            "objective": "5x",
            "image_base64": base64.b64encode(image_bytes(pnginfo=metadata)).decode(),
        },
    )
    assert response.status_code == 200, response.get_json()
    assert (
        rig.client.post(
            BASE + "/search-profiles/create", headers=HEADERS, json={"name": "x" * 70_000}
        ).status_code
        == 413
    )
