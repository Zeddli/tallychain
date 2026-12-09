"""Tests for ml.autolabel: self-labelling synthetic frames into YOLO format.

No ultralytics needed. Skips cleanly if cv2.aruco is unavailable.
"""

from pathlib import Path

import pytest

try:
    import cv2
    cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    HAS_ARUCO = True
except Exception:
    HAS_ARUCO = False

pytestmark = pytest.mark.skipif(not HAS_ARUCO, reason="cv2.aruco unavailable")


@pytest.fixture()
def three_synthetic_frames(tmp_path: Path) -> Path:
    from ml.make_sample import render_scene

    raw = tmp_path / "raw"
    raw.mkdir()
    for seed in (0, 1, 2):
        cv2.imwrite(str(raw / f"synthetic_{seed:03d}.jpg"), render_scene(seed))
    return raw


def test_autolabel_creates_yolo_layout(three_synthetic_frames: Path, tmp_path: Path):
    from ml.autolabel import CLASS_CARTON, CLASS_TROLLEY, build_dataset

    out = tmp_path / "yolo"
    summary = build_dataset(three_synthetic_frames, out, val_frac=0.2)

    assert summary["labelled"] == 3
    assert (out / "data.yaml").exists()
    images = list((out / "images" / "train").glob("*.jpg")) + \
        list((out / "images" / "val").glob("*.jpg"))
    labels = list((out / "labels" / "train").glob("*.txt")) + \
        list((out / "labels" / "val").glob("*.txt"))
    assert len(images) == 3
    assert len(labels) == 3
    assert len(list((out / "preview").glob("*.jpg"))) >= 1

    classes_seen = set()
    for label in labels:
        for line in label.read_text().splitlines():
            parts = line.split()
            assert len(parts) == 5
            classes_seen.add(int(parts[0]))
            nx, ny, nw, nh = map(float, parts[1:])
            for v in (nx, ny, nw, nh):
                assert 0.0 <= v <= 1.0
    # each synthetic scene has >=1 carton and exactly 1 trolley
    assert classes_seen <= {CLASS_CARTON, CLASS_TROLLEY}
    assert classes_seen == {CLASS_CARTON, CLASS_TROLLEY}


def test_autolabel_counts_boxes(three_synthetic_frames: Path, tmp_path: Path):
    from ml.autolabel import build_dataset

    out = tmp_path / "yolo"
    summary = build_dataset(three_synthetic_frames, out, val_frac=0.2)
    assert summary["carton_boxes"] >= 3   # each scene draws 2-5 cartons
    assert summary["trolley_boxes"] == 3  # exactly one trolley per scene
    assert summary["negatives"] == 0      # every synthetic scene has markers
