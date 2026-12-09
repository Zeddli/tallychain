"""Trolley markers ride the floor plan: their pixel position is normalised
to the frame size (x/w * floor_w, y/h * floor_h), independent of px_per_cm,
so the 3D trolley follows the camera in floor centimetres."""

from vision import worker


def test_trolley_obs_normalised_to_frame():
    dets = [(10, 480.0, 240.0, 20.0), (11, 240.0, 720.0, 18.0)]
    obs = worker._trolley_observations(dets, 960.0, 720.0, {"w": 60.0, "h": 45.0}, 1.0)
    assert len(obs) == 2
    by_id = {o.marker_id: o for o in obs}
    assert (by_id[10].x, by_id[10].y) == (30.0, 15.0)
    assert (by_id[11].x, by_id[11].y) == (15.0, 45.0)
    assert all(o.source == "cctv" for o in obs)


def test_trolley_ids_are_not_in_floor_detections():
    px_scale = worker.scale.PixelScale(initial=16.0)
    dets = [(10, 100.0, 100.0, 20.0), (100, 200.0, 200.0, 5.0)]
    obs = worker._floor_detections(dets, px_scale, None, 1.0)
    assert [o.marker_id for o in obs] == [100]


def test_fetch_floor_uses_backend_state():
    class FakeResp:
        def json(self):
            return {"floor": {"w": 60.0, "h": 45.0}}

    class FakeClient:
        def get(self, url):
            assert url.endswith("/state")
            return FakeResp()

    assert worker._fetch_floor(FakeClient(), "http://api", {"w": 1.0, "h": 1.0}) == {
        "w": 60.0,
        "h": 45.0,
    }


def test_fetch_floor_keeps_previous_on_error():
    class Boom:
        def get(self, url):
            raise RuntimeError("backend down")

    assert worker._fetch_floor(Boom(), "http://api", {"w": 60.0, "h": 45.0}) == {
        "w": 60.0,
        "h": 45.0,
    }
