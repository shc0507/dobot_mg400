"""Rim candidate exclusion does not erase a usable survey comparison."""

from test_sample_search_confidence_integration import scored
from test_sample_search_scan import scan as scan
from test_sample_search_scan import start, visible, wait

from orchestrator.sample_search.scan_candidates import mark_rim_candidates
from orchestrator.sample_search.scan_coverage import survey_coverage


def test_survey_compares_usable_rim_view_but_excludes_its_candidate(scan):
    manager, _, adapter, _ = scan

    def boundary(*args, **kwargs):
        result = visible(*args, **kwargs)
        result["boundaries"] = [{"normal_px": [-1, 0], "endpoints": [[400, 0], [400, 480]]}]
        return result

    manager.visibility = boundary
    manager.matcher = lambda *args, **kwargs: scored([320, 240], 95)
    run = wait(manager, start(scan, max_tiles=1, initial_autofocus=False))
    assert run["tiles"][0]["usable"] is True
    assert run["tiles"][0]["match_status"] == "matched"
    assert run["observations"][-1]["confidence_score"] == 95
    assert run["candidates"][0]["eligibility_reason"] == "inferred_rim_overlap"
    assert not run["candidates"][0]["eligible"]
    assert not run.get("selection") and not adapter.moves
    report = manager.records.load(run["id"])
    assert "uncompared_view" not in survey_coverage(report["plan"])["survey_unresolved_reasons"]


def test_rim_annotation_does_not_relabel_actual_unusable_match():
    original = {"status": "unusable", "candidates": []}
    assert mark_rim_candidates(original, {}, preserve_match_status=True) == original


def test_legacy_rim_annotation_still_blocks_early_centering():
    result = mark_rim_candidates(
        scored([320, 240], 95),
        {"boundaries": [{"normal_px": [-1, 0], "endpoints": [[400, 0], [400, 480]]}]},
    )
    assert result["status"] == "unusable"
    assert result["candidates"][0]["visibility"] == "inferred_rim_overlap"
