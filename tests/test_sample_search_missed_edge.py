"""Raw-derived microscope borders retain direction despite defocus and clipping."""

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from test_sample_search_edge_recovery import wait
from test_sample_search_manual_flow import MATRIX
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start
from test_sample_search_scan_blurred_edge import transit_scene
from test_sample_search_scan_edges import analyze

from orchestrator.sample_search.scan_edge_policy import decision

FIXTURES = Path(__file__).parent / "fixtures" / "sample_search"


def image(name):
    # Fixtures are grayscale INTER_AREA thumbnails of raw microscope frames.
    # No contrast, blur, or geometry correction is applied to the stored pixels.
    pixels = cv2.imread(str(FIXTURES / (name + ".png")), cv2.IMREAD_GRAYSCALE)
    assert pixels is not None and pixels.shape == (384, 512)
    return pixels


@pytest.mark.parametrize(
    "name,gain,offset",
    [
        ("window_right_edge_soft", 1, -10),
        ("window_right_edge_soft", 1, 0),
        ("window_right_edge_soft", 1, 10),
        ("window_right_edge_soft", 0.85, 8),
        ("window_right_edge_soft", 1.05, -5),
        ("window_right_edge_soft_clipped", 0.85, 8),
        ("window_right_edge_soft_clipped", 1, 0),
        ("window_right_edge_soft_clipped", 1.05, -5),
    ],
)
@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
def test_raw_soft_border_survives_rotations_and_exposure(tmp_path, name, orientation, gain, offset):
    pixels = np.clip(image(name).astype(float) * gain + offset, 0, 255).astype(np.uint8)
    result = analyze(tmp_path, np.rot90(pixels, orientation))
    edge = result["edge"]
    assert edge and edge["detected"], result.get("edge_diagnostics")
    expected = [(1, 0), (0, -1), (-1, 0), (0, 1)][orientation]
    assert np.dot(edge["normal_px"], expected) > 0.95
    assert 0.35 < edge["dark_fraction"] < 0.60
    assert edge["evidence"] == "inferred_exterior" and not edge["prunable"]
    transition = edge["transition"]
    assert transition["method"] == "bounded_multiscale_contrast"
    assert transition["fraction_of_global_contrast"] >= 0.60
    assert transition["radius_thumbnail_px"] <= round(384 * 0.16)
    assert edge["local_contrast"] >= max(5, edge["contrast"] * 0.08 - 1)
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
@pytest.mark.parametrize("gain", [0.2, 0.25])
def test_local_contrast_below_absolute_floor_remains_unknown_with_diagnostic(
    tmp_path, orientation, gain
):
    # Quantization tolerance must not waive the absolute local contrast floor.
    pixels = image("window_right_edge_soft").astype(float) * gain
    result = analyze(tmp_path, np.rot90(pixels.astype(np.uint8), orientation))
    assert result["edge"] is None
    diagnostics = result["edge_diagnostics"]
    assert not diagnostics["detected"]
    rejected = next(row for row in diagnostics["candidates"] if row["dark_fraction"] > 0.4)
    assert rejected["reason"] == "local_contrast_too_low"
    assert rejected["local_contrast"] < rejected["required_local_contrast"]
    assert rejected["required_local_contrast"] == 5
    assert rejected["scales"] == []


@pytest.mark.parametrize("orientation", [0, 1, 2, 3])
def test_raw_interior_texture_does_not_supply_exterior_evidence(tmp_path, orientation):
    result = analyze(tmp_path, np.rot90(image("window_interior_texture"), orientation))
    assert result["usable"]
    assert result["edge"] is None


def test_raw_border_quality_is_separate_from_direction_and_turnback(tmp_path):
    partial = analyze(tmp_path, image("window_right_edge_soft"))
    clipped = analyze(tmp_path, image("window_right_edge_soft_clipped"))
    assert partial["usable"] and not clipped["usable"]
    assert partial["edge"] and clipped["edge"]
    previous = {"position_rotations": {"x": 1, "y": 1}}
    position = {"x": 0, "y": 1}
    result = decision(partial, position, previous, [[100, 0], [0, 100]])
    assert result["action"] == "turnback" and result["reason"] == "outward_dark_intrusion"
    result = decision(clipped, position, previous, [[100, 0], [0, 100]])
    assert result["action"] == "turnback" and result["reason"] == "dominant_dark_view"


@pytest.mark.parametrize("name", ["window_right_edge_soft", "window_right_edge_soft_clipped"])
@pytest.mark.parametrize("autofocus", [False, True])
def test_real_border_returns_and_searches_another_area(scan, autofocus, name):
    manager, _, adapter, _ = scan
    # The simulated camera uses 640x480. Restore that geometry, then run the
    # actual visibility detector, which applies its normal bounded downsample.
    pixels = cv2.resize(image(name), (640, 480))
    trigger, _, _ = transit_scene(scan, pixels)
    run = wait(manager, start(scan, max_tiles=14, step_px=60, initial_autofocus=autofocus))
    assert trigger
    assert run["status"] == "incomplete" and run["reason"] == "view_budget", run["message"]
    edge_id = trigger[0]["observation"]["id"]
    edge_pose = trigger[0]["observation"]["position_rotations"]
    rows = run["motion_views"]
    edge_view = next(row for row in rows if row["observation_id"] == edge_id)
    assert edge_view["usable"] is (name == "window_right_edge_soft")
    assert edge_view["visibility"]["edge_decision"]["action"] == "turnback"
    assert edge_view["visibility"]["edge"]["normal_px"][0] > 0.95
    returned = next(row for row in run["log"] if row["code"] == "edge_returned")
    return_id = returned["details"]["observation_id"]
    return_index = next(i for i, row in enumerate(rows) if row["observation_id"] == return_id)
    assert rows[return_index]["usable"]
    assert any(
        row["purpose"] == "scan"
        and np.linalg.norm(
            MATRIX @ [row["position_rotations"][axis] - edge_pose[axis] for axis in ("x", "y")]
        )
        > 60
        for row in rows[return_index + 1 :]
    )
    assert any(row["observation_id"] == edge_id for row in run["edge_events"])
    assert manager.records.load(run["id"])["edge_events"] == run["edge_events"]
    assert len(adapter.commands) == int(autofocus)
    assert all(action == "autofocus" for action, _ in adapter.commands)
    assert all(row["focus"]["status"] == "height_retained" for row in rows)
    assert not run["coverage"]["survey_complete"] and not run.get("selection")
    assert adapter.position["insert"] == 3 and not adapter.stops
