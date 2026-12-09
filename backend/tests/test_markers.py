"""Table marker sheets: A4 at 300 dpi, exact physical size, small markers
still detectable by the tuned detector."""

import cv2
import numpy as np

from vision import markers


def test_sheets_written_as_a4_300dpi(tmp_path):
    paths = markers.make_sheets(str(tmp_path))
    assert len(paths) == 4
    names = {p.split("/")[-1] for p in paths}
    assert names == {"cartons_top.png", "cartons_front.png", "trolleys.png", "corners.png"}
    for p in paths:
        img = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
        assert img is not None
        assert img.shape == (markers.A4_H_PX, markers.A4_W_PX)  # A4 portrait at 300 dpi


def test_carton_marker_is_one_cm():
    img = markers._render(105, markers.CARTON_MARKER_CM)
    expected = round(markers.CARTON_MARKER_CM * markers.PX_PER_CM)  # 1 cm at 300 dpi
    assert abs(img.shape[0] - expected) <= 1


def test_detector_finds_trolley_markers_on_sheet(tmp_path):
    paths = markers.make_sheets(str(tmp_path))
    img = cv2.imread(str(tmp_path / "trolleys.png"), cv2.IMREAD_GRAYSCALE)
    detector = _tuned_detector()
    corners, ids, _ = detector.detectMarkers(img)
    assert ids is not None
    found = {int(i) for i in ids.flatten()}
    assert {10, 11, 12} <= found


def test_detector_finds_most_carton_markers_on_sheet(tmp_path):
    markers.make_sheets(str(tmp_path))
    img = cv2.imread(str(tmp_path / "cartons_top.png"), cv2.IMREAD_GRAYSCALE)
    detector = _tuned_detector()
    corners, ids, _ = detector.detectMarkers(img)
    assert ids is not None
    found = [int(i) for i in ids.flatten()]
    assert len(found) >= 90  # 100 markers on the sheet, edges tolerate a few misses
    assert all(100 <= mid <= 249 for mid in found)
    # detected side ~ 1 cm at 300 dpi
    sides = [float(np.linalg.norm(c[0][0] - c[0][1])) for c in corners]
    assert min(sides) > 100  # well above the 15-25 px camera-frame size


def _tuned_detector() -> cv2.aruco.ArucoDetector:
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    params.minMarkerPerimeterRate = 0.01
    params.adaptiveThreshWinSizeMin = 3
    return cv2.aruco.ArucoDetector(dictionary, params)


def test_worker_detector_tuned_for_small_markers():
    from vision import worker

    p = worker.tuned_params()
    assert p.cornerRefinementMethod == cv2.aruco.CORNER_REFINE_SUBPIX
    assert p.minMarkerPerimeterRate <= 0.01
    assert p.adaptiveThreshWinSizeMin == 3
