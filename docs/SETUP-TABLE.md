# Table setup (no board, no stickers)

TallyChain runs on a plain table: miniature 4-level shelf racks, pallet
trolleys with a 1.8 cm marker on top, and ~1.5 cm cartons with a 1 cm marker
on the top face and another on the front face. One phone camera sits
directly overhead; its frame IS the floor plan.

## 1. Print the markers (100% / actual size)

    python -m vision.markers out/markers

Generates A4 sheets at 300 dpi:

- `cartons_top.png`, `cartons_front.png` — 1 cm markers, IDs 100-249, one
  copy per sheet (one for a carton's top face, one for its front face)
- `trolleys.png` — 1.8 cm markers, IDs 10-12 (T1-T3)
- `corners.png` — 6 cm, only needed if you ever use the optional board
  (homography) mode

**Print at 100% / "actual size". Never "fit to page"** — the scale
calibration assumes 1 printed cm = 1 real cm. Cut along the thin grey lines;
the 3 mm white gap around each marker is part of the design, keep it.

## 2. Place the props

- Put the racks on the table, any positions, 1-4 racks. No stickers on the
  racks.
- Stick one 1 cm marker on each carton's top face and one on its front
  face; one 1.8 cm marker on top of each trolley.

## 3. Mount the overhead phone

- Fix a phone directly overhead, 35-45 cm above the table, camera looking
  straight down.
- Start IP Webcam on it (1920x1080). Note the URL, e.g.
  `http://<phone-ip>:8080/video`.
- Optional second phone facing the racks, same app; its URL is the rack
  camera.

## 4. Start the backend and the vision worker

    uv run uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
    uv run python -m vision.worker --source http://<phone-ip>:8080/video --api http://<laptop-ip>:8000

For the rack camera (second phone):

    uv run python -m vision.worker --source http://<rack-phone-ip>:8080/video --api http://<laptop-ip>:8000 --mode rack

The worker converts pixels to cm by measuring the markers (no corner
markers needed), reports the floor size to the backend, and streams the
latest snapshot to the setup page. Nothing leaves the laptop.

## 5. Calibrate the racks

1. Open `http://<laptop-ip>:5173/setup` (dev) or the built-in page, or
   follow **Set up racks** in the dashboard footer. The dashboard shows a
   hint until racks are calibrated.
2. **Racks** tab: drag a rectangle around each rack on the live snapshot,
   in reading order — the first is Rack A, the pick face (where the load
   cell sits). 1-4 racks. **Save**.
3. **Rack camera** tab (only if a second phone faces the racks): pick a
   rack, click each shelf surface top-down (4 lines), then click the left
   and right x limits. **Save shelf lines**. The rack worker uses these
   lines to tell which level a carton sits on; printed shelf markers are
   only a fallback.

Racks, shelf lines and the last measured scale persist in
`calibration.json` in the repo root (git-ignored). Delete the file to
start over.

## 6. Run the demo

Without a camera you can replay the scripted demo instead of the worker:

    uv run python -m sim.simulator --scenario demo --api http://localhost:8000

## Troubleshooting

- **"No snapshot yet" on /setup** — the worker is not running or the URL
  is wrong; check the worker output.
- **Floor size looks wrong** — the scale comes from detected markers;
  make sure at least one carton or trolley with a marker is visible and
  the printout was at 100%.
- **Rack in the wrong place** — redraw it in /setup; saving replaces all
  racks, so draw every rack again before saving.
