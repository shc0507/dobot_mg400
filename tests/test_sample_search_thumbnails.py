"""Small candidate previews retain the original camera geometry and raw evidence."""

import hashlib
import io

import pytest
from PIL import Image

from orchestrator.sample_search.scan_records import ScanRecords


def test_thumbnail_reduces_transfer_size_without_changing_raw_evidence(tmp_path):
    records = ScanRecords(tmp_path)
    identifier, name = "a" * 32, "b" * 32 + ".png"
    directory = records.directory(identifier)
    directory.mkdir()
    path = directory / name
    Image.new("RGB", (2592, 1944), "purple").save(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    payload = records.thumbnail(identifier, name)
    with Image.open(io.BytesIO(payload)) as image:
        assert image.format == "JPEG" and image.size == (640, 480)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert records.thumbnail(identifier, name) == payload


@pytest.mark.parametrize("name", ["report.json", "reference.png", "../report.json", "fake.png"])
def test_thumbnail_requires_a_saved_observation_image(tmp_path, name):
    with pytest.raises(ValueError):
        ScanRecords(tmp_path).thumbnail("a" * 32, name)


def test_thumbnail_cannot_access_paths_outside_a_saved_run(tmp_path):
    with pytest.raises(ValueError):
        ScanRecords(tmp_path).thumbnail("../outside", "a" * 32 + ".png")
