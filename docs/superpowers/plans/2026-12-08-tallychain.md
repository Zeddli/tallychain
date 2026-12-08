# TallyChain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A working FMCG warehouse demo where an overhead AI camera tracks every trolley and carton, and a web app shows a live map of where each trolley is, whether it is moving or idle, and what products are on it, spots shortages and delays on racks and trolleys, produces a rebalance-and-replenish strategy (fetch before reorder, move idle trolleys), sends tasks to a runner app, and (optional add-on, built last) lets the user run "what-if" simulations of future demand to test the strategy before it happens.

**Architecture:** One laptop runs everything for the demo. A Python vision worker reads ArUco markers from a camera (phone camera tonight, USB webcam tomorrow), converts pixels to board coordinates, and posts observations to a FastAPI backend. The backend keeps an SQLite event log, derives trolley state, carton locations, mismatches, forecasts and tasks, and pushes them over a WebSocket to one React app with four routes: `/dashboard` (live map), `/runner`, `/picker`, `/simulate`. ESP32 firmware (smart trolley, smart pick face) posts to the same API. Tencent Cloud deployment is the last phase.

**Tech Stack:** Python 3.11, OpenCV (`opencv-contrib-python>=4.8`, `cv2.aruco.ArucoDetector`), FastAPI + Uvicorn, SQLite (stdlib `sqlite3`), pytest; React 18 + Vite + TypeScript, SVG map; ESP32 Arduino core (`HTTPClient`, `HX711` library by Bogdan Necula, `Adafruit_NeoPixel` if a WS2812 is used).

**Spec:** TallyChain PRD (https://claude.ai/artifact/4pat8DMGUeMYRzHrH5AUNn) and TRD (https://claude.ai/artifact/U3xt9de8qgGZip8S2mNLpb), plus the concept confirmed on 8 Dec 2026: FMCG target; AI camera detects stock movement; trolleys tracked; web app map shows trolley location, moving/idle, and contents; AI spots shortages and delays on racks and trolleys and proposes rebalance/replenish strategies; users can simulate future scenarios (what-if).

**Front-end look, layout, colours, wording and user flow:** `docs/design/2026-12-08-tallychain-frontend-design.md`. It wins over this plan on anything visual; this plan wins on data and routes.

**Where this plan and the PRD/TRD disagree, this plan wins.** The PRD/TRD still mention Telegram/WhatsApp alerts and an older customer; ignore both. Tasks reach phones only through the TallyChain web app.

## Global Constraints

- Hardware arrives 9 Dec 2026, 10:00. Phases 0–4 must run with **no purchased hardware** (phone camera + printed or on-screen markers + simulator).
- Images never leave the laptop. Only counts, IDs, coordinates and SHA-256 photo hashes are sent anywhere.
- No chat apps (no Telegram/WhatsApp). Tasks reach phones only through the TallyChain web app.
- All stock maths is deterministic Python. No LLM computes a number.
- Board is 120 × 75 cm. Coordinates everywhere are board centimetres, origin at the top-left corner marker.
- ArUco dictionary: `DICT_4X4_250`. ID plan: 0–3 board corners (TL, TR, BR, BL); 10–12 trolleys T1–T3; 20–31 shelf-level markers (see below); 100–249 cartons. Every carton carries the **same ID twice**: one sticker on top (overhead camera) and one on the front face (rack camera).
- **Two cameras.** `cctv` = overhead camera (trolleys, cartons on the floor and on trolleys, x/y on the board). `rackcam` = camera facing the front of the racks (which rack and which shelf level each carton is on). Tonight both can be phones; tomorrow the overhead one is the USB webcam and the rack one is a second webcam or a phone.
- Shelf-level markers sit on the front edge of each shelf board, one at the left end and one at the right end. Racks have 3 levels, numbered from the bottom (level 1 = floor shelf). IDs (left, right): `RESERVE` L1 20/21, L2 22/23, L3 24/25; `FORWARD` L1 26/27, L2 28/29, L3 30/31. A carton is on the level whose shelf marker is the nearest one *below* it in the rack-camera image, between that level's left and right markers.
- Zones (x ranges in cm, full board depth): `RESERVE` 0–24, `FORWARD` 24–48, `AISLE` 48–84, `STAGING` 84–104, `DISPATCH` 104–120.
- SKUs by carton ID range: 100–129 `MILO-24`, 130–159 `DETTOL-12`, 160–189 `MAGGI-30`, 190–219 `COKE-24`, 220–249 `PAMPERS-4`. Unit value (RM per carton): 96, 84, 33, 52, 180.
- Demo thresholds (all in `config.py`, tunable): `IDLE_AFTER_S = 20`, `LAST_SEEN_AMBER_S = 10`, `CARTON_ON_TROLLEY_RADIUS_CM = 8`, `MISSING_AFTER_S = 15`, `RUNOUT_ALERT_MIN = 15`, `PICK_RATE_WINDOW_S = 600`, `CONF_MIN = 0.8`, `RESERVE_FLOOR = 2` cartons per SKU per location, `STALL_AFTER_S = 30`, `TASK_ETA_S = 90`, `COVER_MIN = 30` (strategy refills to 30 minutes of demand), `TARGET_EMPTY_TROLLEYS = {"FORWARD": 1}`, `REORDER_LEAD_MIN = 60`, `SIM_FETCH_MIN = 3`, `SIM_MOVE_MIN = 5`.
- "AI" in the strategy and simulator means forecasting + rule-based optimisation in Python. An LLM (for example the organiser-provided model) may only turn an already computed plan into a plain-language explanation; it never changes a quantity.
- **Python layout.** `backend/`, `backend/app/`, `vision/` and `sim/` are packages (each has an empty `__init__.py`). Run everything from the repo root as modules: `python -m vision.worker`, `python -m vision.markers`, `python -m sim.simulator`, `uvicorn backend.app.main:app`. `pyproject.toml` sets `[tool.pytest.ini_options] pythonpath = ["."]` so tests can import `backend.app.*` and `vision.*`.
- **Phones reach the laptop over the LAN.** `web/src/api.ts` builds the API and WebSocket URLs from `window.location.hostname` with port 8000, never `localhost`. Run Vite with `--host` and Uvicorn with `--host 0.0.0.0`. FastAPI enables CORS for all origins (demo only).
- Code freeze at 9 Dec 2026, 20:00 equivalent (hour 20 of the build). After that, bug fixes only.

## Review Focus

- **A trolley marker is hidden for a few frames** (hand over it, lift, metal rack): the trolley must stay on the map at its last position, turn amber after `LAST_SEEN_AMBER_S`, and never be marked lost or jump to (0,0). Test in Task 3.
- **A carton is stacked under another and the camera cannot see it:** its location must not change and it must not be counted missing; only `MISSING_AFTER_S` without being seen *and* its location's count dropping (load cell or neighbours) raises a mismatch. Test in Task 4.
- **The camera sees the same marker twice in one frame** (reflection, duplicate print): count it once, at the mean position. Test in Task 2.
- **A planned pick wave drains a rack fast:** the forecast must ignore picks inside a logged wave and must not raise a run-out alert for them. Test in Task 5.
- **Redistribution would empty a donor:** the ladder must never take a donor below `RESERVE_FLOOR`. Test in Task 6.
- **A carton sits on a zone boundary or is seen by both cameras:** its location must not flip back and forth, and no false `move` events (which would look like picks and trigger false run-out alerts). Location changes need confirmation, and a fresh trolley reading beats the rack camera. Test in Task 4.
- **The strategy runs every second:** it must never create a second fetch/move/reorder for stock that an open task is already bringing. Test in Task 6b.

---

## File Structure

```
tallychain/
  backend/app/
    config.py        # all constants above, zone rectangles, SKU table
    models.py        # dataclasses: Observation, TrolleyState, CartonState, Alert, Task, PickWave
    zones.py         # zone_of(x, y) -> str
    store.py         # SQLite event log + in-memory state; single source of truth
    tracking.py      # trolley position/status/contents derivation
    cartons.py       # carton location + movement + missing detection
    forecast.py      # run-out minutes per (sku, location)
    ladder.py        # fetch -> move -> reorder recommendation
    delays.py        # stalled trolleys, late tasks, staging dwell
    strategy.py      # rebalance + replenish plan with before/after score
    explain.py       # optional: plain-language explanation of a plan (LLM or template)
    whatif.py        # future scenario simulation: no-action vs TallyChain strategy
    search.py        # where is SKU X
    api.py           # FastAPI routes + WebSocket broadcast
    main.py          # app factory, background tick loop (1 Hz)
  backend/tests/     # pytest, one file per module
  vision/
    markers.py       # generate printable marker sheets + board corner sheet (PDF/PNG)
    board.py         # homography from corner markers: pixels -> board cm
    rack_view.py     # rack camera: shelf lines from level markers, carton -> (rack, level)
    worker.py        # capture loop -> POST /observations
  sim/simulator.py   # scripted demo events when no camera
  web/src/
    api.ts           # REST + WebSocket client, typed events
    state.ts         # React store fed by WS
    map/FloorMap.tsx # isometric SVG floor plan
    map/Trolley.tsx  # trolley icon: position, status colour, carton badges
    map/Route.tsx    # path from runner to target
    panels/TrolleyPanel.tsx  # click a trolley: contents, status, task
    panels/AlertList.tsx     # exceptions + RM at risk
    panels/SearchBar.tsx     # find SKU -> highlight
    panels/StrategyPanel.tsx # current plan, actions, before/after score
    panels/RackPanel.tsx     # click a rack: front view, stock per level
    pages/Dashboard.tsx, pages/Runner.tsx, pages/Picker.tsx, pages/Simulate.tsx
  firmware/trolley/trolley.ino     # button + LED
  firmware/smartface/smartface.ino # load cell + HX711
```

## Phases and timing

| Phase | When | Tasks | Demo state at end |
|---|---|---|---|
| 0 Setup | Tonight, h0–1 | 1 | Repo runs, markers printed |
| 1 Vision on phone cameras | Tonight, h1–5 | 2, 2b | Marker positions in board cm; carton rack + level from the rack camera |
| 2 Trolley + carton brain | Tonight, h4–8 | 3, 4 | Trolley location, moving/idle, contents, missing cartons |
| 3 Live map web app | Tonight, h8–12 | 7, 8 | **Map shows trolleys moving with contents** (first full run, then sleep) |
| 4 Shortage, delay, strategy + apps | Day 2, before 10:00 and h12–16 | 5, 6, 6b, 9 | Run-out and delay alerts, rebalance/replenish plan, runner/picker apps |
| 4b What-if simulator (**optional, built last**) | Day 2, only after Tasks 1–11 all pass a full run; the user decides then whether to build it | 9b | Simulate a Raya promotion: stock with vs without TallyChain |
| 5 Hardware | Day 2, 10:00–h20 | 10, 11 | Webcam on board, smart trolley, smart pick face |
| 6 Cloud + polish | Day 2, if time | 12 | Dashboard on Tencent Cloud over U Mobile 5G |
| 7 Freeze + rehearse | Day 2, h20+ | 13 | Backup video, 10 rehearsals |

Tasks 5/6 depend only on Task 4's `CartonState`; they may run before Task 7 if the map work stalls.

---

### Task 1: Repo, config, markers

**Files:**
- Create: `backend/__init__.py`, `backend/app/__init__.py`, `vision/__init__.py`, `sim/__init__.py` (all empty), `backend/app/config.py`, `backend/app/models.py`, `backend/app/zones.py`, `backend/tests/test_zones.py`, `vision/markers.py`, `.gitignore` (`node_modules/`, `__pycache__/`, `*.db`, `out/`, `firmware/**/secrets.h`), `pyproject.toml` (deps: fastapi, uvicorn[standard], python-multipart, opencv-contrib-python>=4.8, numpy, httpx, pytest; plus `[tool.pytest.ini_options] pythonpath = ["."]`), `web/` via `npm create vite@latest web -- --template react-ts`

**Interfaces:**
- Produces: `config.ZONES: dict[str, tuple[float, float]]` (x_min, x_max); `config.SKU_RANGES: list[tuple[int, int, str, float]]` (id_lo, id_hi, sku, rm); `config.sku_of(marker_id: int) -> str | None`; `zones.zone_of(x: float, y: float) -> str | None` (None off-board); dataclasses in `models.py`:
  - `Observation(ts: float, marker_id: int, x: float, y: float, conf: float, source: Literal["cctv","rackcam","picker"], rack: str | None = None, level: int | None = None)` (for `rackcam`, `x`/`y` are 0 and `rack`/`level` are set)
  - `TrolleyState(id: str, x: float, y: float, zone: str | None, status: Literal["moving","idle","last_seen"], last_seen_ts: float, contents: dict[str, int], task_id: str | None)`
  - `CartonState(marker_id: int, sku: str, location: str, x: float, y: float, last_seen_ts: float, missing: bool, level: int | None = None, count_at_seen: int = 0, pending_loc: str | None = None, pending_since: float | None = None, cctv_trolley_ts: float = 0.0)` where `location` is a zone name or a trolley id, `level` is set only while the carton is on a rack, `count_at_seen` is how many cartons were visible at its location when it was last seen (for the missing rule), and the last three fields support the confirmation and camera-priority rules in Task 4
  - `Alert(id: str, ts: float, kind: Literal["missing","runout","check","delay"], text: str, rm_at_risk: float, location: str)`
  - `Task(id: str, ts: float, kind: Literal["fetch","move","reorder","check","rebalance"], sku: str, qty: int, src: str, dst: str, status: Literal["open","accepted","done"], accepted_ts: float | None = None)` (for `rebalance`, `sku` is `""`, `qty` is 0 and `src` is the trolley id)
  - `PickWave(start_ts: float, end_ts: float, sku: str, location: str)`

- [ ] **Step 1: Write the failing tests** in `test_zones.py`: `zone_of(10, 30) == "RESERVE"`, `zone_of(24, 30) == "FORWARD"` (left-inclusive), `zone_of(119.9, 74) == "DISPATCH"`, `zone_of(130, 10) is None`, `zone_of(50, -1) is None`; `sku_of(100) == "MILO-24"`, `sku_of(249) == "PAMPERS-4"`, `sku_of(11) is None`.
- [ ] **Step 2: Run** `pytest backend/tests/test_zones.py -v` → FAIL (module missing).
- [ ] **Step 3: Implement** `config.py`, `models.py`, `zones.py` with the Global Constraints values.
- [ ] **Step 4: Run** the tests → PASS.
- [ ] **Step 5: Implement `vision/markers.py`**: `make_sheets(out_dir: str) -> list[str]` writes PNGs: corners (IDs 0–3, 6 cm), trolleys (10–12, 4 cm), cartons (100–249, 2.5 cm, SKU name printed under each, **two copies of every ID**: one for the top face and one for the front face). Run `python -m vision.markers out/markers`; expected: files listed, open one and see 4×4 markers. Send `out/markers` to Teammate B to print.
- [ ] **Step 6: Commit** `git init && git add -A && git commit -m "feat: config, zones, marker sheets"`

### Task 2: Vision worker on the phone camera

**Files:**
- Create: `vision/board.py`, `vision/worker.py`, `backend/tests/test_board.py`

**Interfaces:**
- Consumes: `config` IDs, board size.
- Produces: `board.fit_homography(corners_px: dict[int, tuple[float,float]]) -> np.ndarray | None` (None unless all of IDs 0–3 present); `board.to_board(H, px: tuple[float,float]) -> tuple[float,float]`; `board.dedupe(detections: list[tuple[int, float, float]]) -> list[tuple[int, float, float]]` (one entry per ID, mean position); `worker.run(source: str | int, api: str)` posts `POST /observations` with `[Observation…]` as JSON at ≤ 10 Hz.

- [ ] **Step 1: Write failing tests**: synthetic corners TL(100,100) TR(1300,100) BR(1300,850) BL(100,850) → `to_board(H,(700,475)) ≈ (60, 37.5)` within 0.5 cm; missing ID 2 → `fit_homography` returns None; `dedupe([(10,1,1),(10,3,3),(11,5,5)]) == [(10,2,2),(11,5,5)]`.
- [ ] **Step 2: Run** `pytest backend/tests/test_board.py -v` → FAIL.
- [ ] **Step 3: Implement** with `cv2.getPerspectiveTransform` (corner order TL, TR, BR, BL mapped to (0,0),(120,0),(120,75),(0,75)) and `cv2.perspectiveTransform`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Implement `worker.run`**: `cv2.aruco.ArucoDetector` with `DICT_4X4_250`; recompute H every 30 frames, reuse last good H otherwise; open the camera with `cv2.CAP_PROP_FOURCC` = MJPG and 1920×1080 (OpenCV defaults to 640×480, which makes 2.5 cm markers too small to read); skip corner IDs 0–3 and shelf IDs 20–31 from posted observations; `conf = 1.0` for a detection (vision has no per-marker score; confidence is lowered later by occlusion logic); `source="cctv"`. Source: phone via DroidCam/IP Webcam URL tonight (e.g. `http://<phone-ip>:4747/video`), `0` for USB webcam tomorrow.
- [ ] **Step 6: Verify manually**: print the corner sheet and two trolley markers (or show on a tablet); run `python -m vision.worker --source <url> --api http://localhost:8000 --dry-run` (prints instead of posting); move a marker 10 cm; expected x changes by 10 ± 2.
- [ ] **Step 7: Commit** `feat: vision worker with board homography`

### Task 2b: Rack camera and shelf levels

**Files:**
- Create: `vision/rack_view.py`, `backend/tests/test_rack_view.py`
- Modify: `vision/worker.py` (add `--mode rack`), `vision/markers.py` (shelf-level sheet, IDs 20–31, 3 cm, label like `FORWARD L2 left`)

**Interfaces:**
- Consumes: `config.SHELF_MARKERS: dict[int, tuple[str, int, str]]` (id → rack, level, `"left"|"right"`; add to `config.py` from the Global Constraints table).
- Produces: `rack_view.shelf_lines(detections: list[tuple[int, float, float]]) -> list[tuple[str, int, float, float, float]]` (rack, level, x_left, x_right, y of the shelf edge = mean y of its two markers; a level is skipped unless both its markers are visible); `rack_view.assign(px: tuple[float, float], lines) -> tuple[str, int] | None`; `worker.run(..., mode="rack")` posts `Observation(source="rackcam", rack=..., level=..., x=0, y=0)` for every carton marker (IDs 100–249) it can assign; trolley and corner markers are ignored in rack mode.

Assignment rule: among shelf lines whose `x_left <= px.x <= x_right` and whose `y > px.y` (image y grows downward), choose the smallest `y`. None if no line qualifies (carton between racks, below the bottom shelf, or on the floor).

- [ ] **Step 1: Write failing tests**: one rack `FORWARD` with lines L1 y=800, L2 y=500, L3 y=200, x 100–400 → carton at (250, 450) → (`FORWARD`, 2); (250, 150) → (`FORWARD`, 3); (250, 780) → (`FORWARD`, 1); (250, 850) → None; (450, 450) → None; a level with only its left marker visible is skipped, so a carton above it falls to the next line below.
- [ ] **Step 2: Run** `pytest backend/tests/test_rack_view.py -v` → FAIL.
- [ ] **Step 3: Implement** `rack_view.py` and `--mode rack`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Verify manually**: phone facing the printed shelf markers and a few cartons; run `python -m vision.worker --mode rack --source <url> --dry-run`; move a carton from level 1 to level 3; expected: printed level changes 1 → 3.
- [ ] **Step 6: Commit** `feat: rack camera with shelf-level detection`

### Task 3: Trolley tracking (location, moving/idle, last seen, contents)

**Files:**
- Create: `backend/app/store.py`, `backend/app/tracking.py`, `backend/tests/test_tracking.py`

**Interfaces:**
- Consumes: `Observation`, `TrolleyState`, `zone_of`, `config`.
- Produces: `Store` with `add_observations(obs: list[Observation]) -> None`, `trolleys: dict[str, TrolleyState]`, `cartons: dict[int, CartonState]`, `alerts: list[Alert]`, `tasks: dict[str, Task]`, `waves: list[PickWave]`, `events: list[dict]` (append-only, also written to SQLite table `event(ts REAL, type TEXT, payload TEXT)`); `tracking.update_trolley(prev: TrolleyState | None, obs: Observation) -> TrolleyState`; `tracking.tick_trolley(t: TrolleyState, now: float, moved_ts: float) -> TrolleyState`; `tracking.contents(trolley: TrolleyState, cartons: dict[int, CartonState]) -> dict[str, int]`. Trolley ids `"T1"`–`"T3"` map from marker 10–12.

Status rules: position change > 2 cm since last sample → `moving`, `moved_ts = obs.ts`; no move for `IDLE_AFTER_S` → `idle`; not observed for `LAST_SEEN_AMBER_S` → `last_seen` (keeps last x, y, zone).

- [ ] **Step 1: Write failing tests**: first observation creates `T1` at (50, 30) zone `AISLE` status `moving`; same position for 21 s → `idle`; no observations for 11 s → `last_seen` with x,y unchanged (Review Focus 1); a new observation after `last_seen` restores `moving`/`idle` correctly; 1 cm jitter does not reset idle timer; `contents` counts cartons whose `location == "T1"` by SKU (`{"MILO-24": 3, "DETTOL-12": 1}`).
- [ ] **Step 2: Run** `pytest backend/tests/test_tracking.py -v` → FAIL.
- [ ] **Step 3: Implement** `tracking.py` and the `Store` skeleton (in-memory dicts + SQLite append in `add_observations`).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: trolley tracking with idle and last-seen`

### Task 4: Carton movement, trolley contents and missing detection

**Files:**
- Create: `backend/app/cartons.py`, `backend/tests/test_cartons.py`
- Modify: `backend/app/store.py` (call `cartons.update` inside `add_observations`, then `tracking.contents`)

**Interfaces:**
- Consumes: `CartonState`, `TrolleyState`, `zone_of`, `config.CARTON_ON_TROLLEY_RADIUS_CM`, `config.MISSING_AFTER_S`.
- Produces: `cartons.locate(x: float, y: float, trolleys: dict[str, TrolleyState]) -> str` (nearest trolley id within radius, else `zone_of`); `cartons.update(prev: dict[int, CartonState], obs: list[Observation], trolleys: dict[str, TrolleyState]) -> tuple[dict[int, CartonState], list[dict]]` returning new states and `move` events `{"type":"move","marker_id","sku","src","dst","ts"}`; `cartons.find_missing(states: dict[int, CartonState], now: float, visible_counts: dict[str, int]) -> list[Alert]`.

Location rules (apply in this order for each carton in a batch, after deduping by marker ID):
1. **Candidate location.** `cctv`: `locate(x, y, trolleys)`. If the result is a trolley id, set `cctv_trolley_ts = obs.ts`. `rackcam`: candidate is `obs.rack` with `obs.level`, **but** ignore the `rackcam` observation entirely if `obs.ts - cctv_trolley_ts < 3` (a fresh overhead reading on a trolley beats the rack camera; a trolley parked in front of the rack must not pull its cartons back onto a shelf).
2. **Confirmation (no flapping).** If the candidate equals the current location, clear `pending_loc`. Otherwise set `pending_loc = candidate` and `pending_since = obs.ts` (if not already pending for that same candidate); the location changes only once the same candidate has been seen for ≥ 1.0 s. Only then emit one `move` event.
3. **Coordinates.** `cctv` updates `x`, `y`. `rackcam` never changes `x`, `y` (it posts 0, 0); a carton first seen only by `rackcam` gets the centre of its rack zone.
4. **Level.** `rackcam` sets `level`. A `cctv` observation in the same zone keeps the level. Moving to a trolley or another zone sets `level = None`.
5. **Source label.** A `move` event's `src` is `"FORWARD/L2"` style (zone/level) when the carton had a level, else the plain location, so the dashboard can say which layer it came from.
6. On every observation set `last_seen_ts = obs.ts` and `count_at_seen` = number of non-missing cartons currently at that location.

Missing rule: a carton not seen for `MISSING_AFTER_S` is missing **only if** `visible_counts[location] < count_at_seen` (its location's visible carton count dropped since it was last seen; `visible_counts` = cartons seen at that location in the last 2 s, raised to the load-cell count where one exists) (a hidden carton under a stack keeps the count the same). Alert text: `"1 × MILO-24 missing between T2 and STAGING"` (src = last location, dst = location of the trolley's current zone, or last location if unknown); `rm_at_risk` = SKU value.

- [ ] **Step 1: Write failing tests** (each bullet is its own test; use observations 0.5 s apart over ≥ 1.5 s whenever a location must change, because of the 1 s confirmation): carton 101 jumping between (23.5, 20) and (24.5, 20) every 0.5 s for 5 s → zero `move` events (Review Focus 6); T1 at (60, 40) with carton 101 on it seen by `cctv`, then a `rackcam` observation for 101 with (`FORWARD`, 1) 1 s later → location stays `T1`; `rackcam` observation for carton 101 with (`FORWARD`, 2) → location `FORWARD`, level 2, x/y not 0; then carton 101 near T1 → one `move` event with `src == "FORWARD/L2"`, `dst == "T1"` and level reset to None; carton 101 at (30, 20) → location `FORWARD`; carton 101 within 8 cm of T1 → location `T1`, one `move` event `FORWARD→T1`; carton seen again in `STAGING` → `move T1→STAGING`; carton unseen 16 s with its location count unchanged → no alert (Review Focus 2); unseen 16 s with count dropped → one `missing` alert with `rm_at_risk == 96.0`; duplicate observation of carton 101 in one batch → one state (Review Focus 3).
- [ ] **Step 2: Run** `pytest backend/tests/test_cartons.py -v` → FAIL.
- [ ] **Step 3: Implement** `cartons.py`; wire into `Store`.
- [ ] **Step 4: Run** all backend tests → PASS.
- [ ] **Step 5: Commit** `feat: carton movement, trolley contents, missing detection`

### Task 5: Run-out forecast

**Files:**
- Create: `backend/app/forecast.py`, `backend/tests/test_forecast.py`

**Interfaces:**
- Consumes: `move` events from Task 4, `PickWave`, `config.PICK_RATE_WINDOW_S`, `config.RUNOUT_ALERT_MIN`.
- Produces: `forecast.rate_per_min(picks: list[float], now: float, waves: list[PickWave], sku: str, location: str) -> float` (0.0 when no picks); `forecast.minutes_left(stock: int, picks: list[float], now: float, waves: list[PickWave], sku: str, location: str) -> float | None` (None when rate is 0); `forecast.runout_alerts(stock_by: dict[tuple[str,str], int], picks_by: dict[tuple[str,str], list[float]], now: float, waves: list[PickWave]) -> list[Alert]`. A pick (demand) = a `move` event whose `src` zone is `FORWARD` (the part before `/`, so `FORWARD/L2` counts) and whose `dst` is a trolley id. Moves from `RESERVE` into `FORWARD` are replenishment, not demand. Stock keys use the zone only: `("MILO-24", "FORWARD")`, all levels summed.

Formula: rate = picks in last window (excluding those inside a wave for that sku+location) ÷ window minutes; minutes left = stock ÷ rate.

- [ ] **Step 1: Write failing tests**: stock 6, 6 picks in last 10 min → 10.0 min and one `runout` alert (10 < 15); stock 30, same picks → 50.0, no alert; same 6 picks all inside a logged `PickWave` → `None`, no alert (Review Focus 4); zero picks → `None`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: run-out forecast with pick waves`

### Task 6: Recommendation ladder (fetch → move → reorder) and tasks

**Files:**
- Create: `backend/app/ladder.py`, `backend/app/search.py`, `backend/tests/test_ladder.py`

**Interfaces:**
- Consumes: `TrolleyState` (status, contents), `CartonState`, `Task`, `config.RESERVE_FLOOR`.
- Produces: `ladder.recommend(sku: str, shortfall: int, target: str, trolleys: dict[str, TrolleyState], stock_by_zone: dict[str, int]) -> list[Task]`; `search.where(sku: str, trolleys, cartons) -> list[dict]` (`{"location","qty","x","y","kind":"trolley"|"zone"}`, trolleys first, idle trolleys before moving ones).

Ladder: (1) idle trolleys holding the SKU **in `RESERVE`, `FORWARD` or `AISLE` only**, largest first → `fetch` (trolleys in `STAGING` or `DISPATCH` hold packed customer orders and are never raided); (2) `RESERVE` amount above `RESERVE_FLOOR` → `move`; (3) remainder → `reorder`. Stop when shortfall is covered.

- [ ] **Step 1: Write failing tests**: shortfall 8, idle T3 holds 8 MILO → one `fetch` task `T3→FORWARD` qty 8; shortfall 8, T3 holds 3, reserve 10 → `fetch 3` + `move 5`; shortfall 8, reserve 3 (floor 2) → `move 1` + `reorder 7` (Review Focus 5); a moving trolley's stock is not used; an idle trolley in `STAGING` holding MILO is not used; `search.where("MILO-24")` lists idle T3 before `RESERVE`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: fetch-before-reorder ladder and SKU search`

### Task 6b: Delay detection and rebalance/replenish strategy

**Files:**
- Create: `backend/app/delays.py`, `backend/app/strategy.py`, `backend/app/explain.py`, `backend/tests/test_delays.py`, `backend/tests/test_strategy.py`

**Interfaces:**
- Consumes: `TrolleyState`, `Task`, `Alert`, `forecast.rate_per_min`, `forecast.minutes_left`, `ladder.recommend`, `config` thresholds.
- Produces:
  - `delays.find_delays(trolleys: dict[str, TrolleyState], tasks: dict[str, Task], now: float) -> list[Alert]`
  - `StrategyPlan(ts: float, actions: list[Task], reasons: list[str], score_before: dict[str, float], score_after: dict[str, float])` dataclass in `models.py`
  - `strategy.plan(trolleys: dict[str, TrolleyState], stock_by: dict[tuple[str, str], int], rates: dict[tuple[str, str], float], open_tasks: dict[str, Task], now: float) -> StrategyPlan`
  - `strategy.score(stock_by: dict[tuple[str, str], int], rates: dict[tuple[str, str], float], trolleys: dict[str, TrolleyState]) -> dict[str, float]` with keys `stockout_risk_min`, `rm_at_risk`, `idle_loaded_trolleys`
  - `explain.explain(plan: StrategyPlan) -> str` (template text by default; if env `TALLY_LLM_URL` is set, POST the plan JSON to it and return its text, falling back to the template on any error or after 3 s)

Delay rules (each gives one `Alert(kind="delay")`, deduplicated by text while still true):
1. **Stalled transfer:** trolley with ≥ 1 carton, status `idle`, zone `AISLE`, idle ≥ `STALL_AFTER_S`. Text: `"T2 stalled in AISLE for 45 s with 6 cartons"`. `rm_at_risk` = sum of its cartons' values.
2. **Late task:** task `accepted` and `now - accepted_ts > TASK_ETA_S`. Text: `"Fetch 8 × MILO-24 (T3 → FORWARD) late by 30 s"`. `rm_at_risk` = qty × SKU value.
3. **Staging dwell:** trolley with ≥ 1 carton, `idle` in `STAGING` ≥ `STALL_AFTER_S`. Text: `"T1 waiting in STAGING for 40 s"`.

Strategy rules, in priority order:
1. For every `(sku, location)` in `FORWARD` with `minutes_left < RUNOUT_ALERT_MIN`: shortfall = `ceil(rate × COVER_MIN) − stock` (skip if ≤ 0); actions from `ladder.recommend(sku, shortfall, "FORWARD", ...)`. Reason: `"MILO-24 runs out in 4 min; fetch 8 from idle T3 instead of reordering"`.
2. For every stalled trolley (delay rule 1): a `check` task to its zone. Reason names the trolley and RM at risk.
3. Trolley rebalance: for each zone in `TARGET_EMPTY_TROLLEYS` with fewer idle empty trolleys than the target, move the nearest idle empty trolley from another zone (`rebalance` task, `src` = trolley id, `dst` = zone).
4. **In-flight stock counts.** Before rule 1, subtract from the shortfall the `qty` of every task with status `open` or `accepted`, kind `fetch`/`move`/`reorder`, the same `sku` and `dst == "FORWARD"`. Then skip any action whose `kind`, `sku`, `src`, `dst` match an open or accepted task, **whatever its qty** (Review Focus 7). For rules 2 and 3 skip if a `check`/`rebalance` task for the same trolley is open or accepted.
`score_after` = `score` recomputed with every action applied (fetch and move add qty to the FORWARD stock; reorder adds nothing within `COVER_MIN`).

- [ ] **Step 1: Write failing tests** (`test_delays.py`): T2 holding 6 MILO, idle in `AISLE` for 31 s → one delay alert with `rm_at_risk == 576.0`; empty idle T2 → no alert; task accepted 91 s ago → late alert; same stalled trolley on two ticks → still one alert.
- [ ] **Step 2: Write failing tests** (`test_strategy.py`): FORWARD MILO stock 4, rate 1.0/min, idle T3 holding 8 MILO, reserve 10 → actions start with `fetch` T3→FORWARD qty 8, then `move` RESERVE→FORWARD qty 8, then `reorder` qty 10 (shortfall = 30 − 4 = 26; 26 − 8 fetched = 18; reserve gives 10 − floor 2 = 8; 10 left to reorder); `score_after["stockout_risk_min"] < score_before["stockout_risk_min"]`; calling `plan` again with those tasks open returns no fetch/move/reorder at all; calling it with the fetch task open and the rate risen to 1.5/min returns no second fetch from T3 (only a larger move or reorder, if still short); FORWARD has no empty trolley and idle empty T2 in `AISLE` → one `rebalance` task T2→FORWARD; `explain.explain(plan)` without `TALLY_LLM_URL` returns a string containing "T3".
- [ ] **Step 3: Run** `pytest backend/tests/test_delays.py backend/tests/test_strategy.py -v` → FAIL.
- [ ] **Step 4: Implement** `delays.py`, `strategy.py`, `explain.py`, and `forecast.rate_per_min` if Task 5 has not.
- [ ] **Step 5: Run** all backend tests → PASS.
- [ ] **Step 6: Commit** `feat: delay detection and rebalance/replenish strategy`

### Task 7: API, WebSocket and simulator

**Files:**
- Create: `backend/app/api.py`, `backend/app/main.py`, `sim/simulator.py`, `backend/tests/test_api.py`

**Interfaces:**
- Consumes: `Store` and all logic modules.
- Produces (exact routes): `POST /observations` (list of Observation) · `POST /handovers` (multipart: `location` field + `photo` file, from the picker app; the backend decodes markers with the same detector, keeps the image only on the laptop, records `photo_sha256`, and returns `{"count": int, "marker_ids": list[int], "photo_sha256": str}`) · `POST /trolleys/{id}/button` · `POST /scale` (`{"location": str, "sku": str, "grams": float}`) · `GET /trolleys/{id}/task` → `{"task_id": str | null, "status": str | null}` (small reply for the ESP32; it must not parse the full state) · `POST /waves` (PickWave) · `POST /tasks/{id}/accept` · `POST /tasks/{id}/done` · `GET /state` → `{"trolleys": [...], "cartons": [...], "alerts": [...], "tasks": [...], "zones": {...}}` · `GET /search?sku=` · `GET /strategy` → current `StrategyPlan` + `explain` text · `POST /strategy/apply` (creates the plan's actions as open tasks) · `POST /whatif` (Task 9b) · `WS /ws` sends `{"type":"snapshot", ...}` on connect then `{"type": "trolley"|"carton"|"alert"|"task", "data": {...}}` on change. `main.py` runs a 1 Hz tick: `tick_trolley` for all, `find_missing`, `runout_alerts`, `find_delays`, then `strategy.plan` (broadcast as `{"type":"strategy","data":...}` when its actions change). Tasks are created only through `POST /strategy/apply` or auto-apply when env `TALLY_AUTO_APPLY=1` (demo default on).
- **Build order:** Task 7 is built tonight, before Tasks 5, 6, 6b and 9b exist. Write the tick as a list of steps and include only modules that exist (`tick_trolley`, `find_missing` tonight). Routes for later tasks (`/search`, `/strategy`, `/strategy/apply`, `/whatif`, `/waves`) return HTTP 501 until their task adds them; each later task's last step is "wire into `main.py` tick and `api.py`".
- SQLite: write all observations of one POST in one transaction (`executemany`); do not commit per row.
- `python -m sim.simulator --scenario demo` posts a scripted run: T1 picks 6 MILO from FORWARD, moves to STAGING; T3 parks idle in `RESERVE` with 8 MILO (returned overflow: hidden stock, not a stalled transfer); a pick spike drains FORWARD; one carton vanishes from T2; T2 then stops in AISLE for 35 s (stalled transfer).

- [ ] **Step 1: Write failing tests** with `fastapi.testclient`: POST two observations for marker 10 → `GET /state` has T1 at the posted x,y; WebSocket receives `snapshot` first; `POST /tasks/{id}/done` sets status `done`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Verify tonight**: `uvicorn backend.app.main:app --reload --host 0.0.0.0` and `python -m sim.simulator --scenario demo`; expected: `GET /state` shows T3 `idle` in `RESERVE` with `{"MILO-24": 8}` and one `missing` alert for T2. **Verify again after Task 6b is wired (Day 2):** also one `runout` alert for MILO at FORWARD and a `fetch` task T3 → FORWARD.
- [ ] **Step 6: Commit** `feat: API, websocket, demo simulator`

### Task 8: Live warehouse map (dashboard)

**Files:**
- Create: `web/src/api.ts`, `web/src/state.ts`, `web/src/map/FloorMap.tsx`, `web/src/map/Trolley.tsx`, `web/src/map/Route.tsx`, `web/src/panels/TrolleyPanel.tsx`, `web/src/panels/AlertList.tsx`, `web/src/panels/SearchBar.tsx`, `web/src/panels/RackPanel.tsx`, `web/src/panels/StrategyPanel.tsx` (shows "No plan yet" until Task 6b exists), `web/src/pages/Dashboard.tsx`

**Interfaces:**
- Consumes: Task 7 routes and WS messages (TypeScript types mirror `models.py` field names exactly).
- Produces: `/dashboard` route.
- **Design:** build every screen from `docs/design/2026-12-08-tallychain-frontend-design.md` (tokens, layout, "Needs you now" column, drawers, copy). Where the map spec below names colours or pulsing, the design file's tokens and motion rules replace them.

**Map view decision is open until Day 2 hardware work:** build it isometric (tilted) now through `map/projection.ts`; the user decides on Day 2 whether to switch to flat top-down (a one-line change in that file).

Map spec: isometric projection `sx = (x - y) * 0.866 * s`, `sy = (x + y) * 0.5 * s`, zones drawn as tinted parallelograms with names; racks as blocks; trolley icon at its x,y, animated with a 300 ms CSS transition; colour by status (design file tokens) — moving `--moving` blue, idle `--idle` slate with an idle-seconds label, last_seen amber with "last seen Ns ago"; carton count badge on each trolley; click opens `TrolleyPanel` (id, zone, status, contents table SKU × qty, current task). Racks: each rack block shows 3 thin stacked bars (one per level) coloured by that level's stock; clicking a rack opens `RackPanel` (new file `web/src/panels/RackPanel.tsx`): a front-view drawing of the rack with levels 3 → 1 top to bottom, each listing SKU × qty, and the last movement per level ("−1 MILO-24 from L2 to T1, 12 s ago"). Search results and alerts name the level, e.g. "MILO-24 · FORWARD · Level 2". Map is grey except exceptions: zones with a `runout` alert get a steady red outline and one pulse when the alert first appears; a `missing` alert draws a red segment between src and dst. `SearchBar`: type SKU → `GET /search` → matching trolleys/zones highlighted, `Route` draws a dashed path from STAGING to the first result. Header shows total RM at risk. Delay alerts: the trolley icon gets an orange ring and an "idle 45 s, 6 cartons" label; late tasks show a clock badge on the target zone. `StrategyPanel` (right side) lists the current plan's actions in priority order with their reasons, a before → after score row ("stock-out risk 11 min → 0 min, RM at risk 576 → 0"), the `explain` text, and an "Apply plan" button that calls `POST /strategy/apply`; applied actions draw dashed arrows on the map from `src` to `dst`.

- [ ] **Step 1: Implement** the components above.
- [ ] **Step 2: Verify** with backend + simulator running: open `http://localhost:5173/dashboard`; expected: three trolleys move, T3 turns purple with "idle" badge, clicking T3 shows `MILO-24 × 8`, search "MILO" highlights T3 and FORWARD, the missing segment appears in red.
- [ ] **Step 3: Verify with the phone camera**: run the vision worker on the printed board; move a trolley marker by hand; expected: icon follows within 1 s; cover it → amber after 10 s; uncover → returns to status.
- [ ] **Step 4: Commit** `feat: live warehouse map dashboard`
- [ ] **Step 5: First full run** (whole team), list breakages, then sleep.

### Task 9: Runner and picker apps (PWA)

**Files:**
- Create: `web/src/pages/Runner.tsx`, `web/src/pages/Picker.tsx`, `web/public/manifest.webmanifest`, service worker via `vite-plugin-pwa`

**Interfaces:**
- Consumes: `task` WS events, `POST /tasks/{id}/accept|done`, `POST /handovers`.

Design: sections 5–6 of the front-end design file. Runner: one full-screen card for the newest open task assigned to anyone ("Fetch 8 × MILO-24 from T3 → FORWARD"), mini-map of the route, big Accept and Done buttons; `navigator.vibrate(300)` and a beep on a new task. Picker: choose location (STAGING/DISPATCH), take a photo with `<input type="file" accept="image/*" capture="environment">` and upload it to the laptop backend over the LAN (no in-browser marker decoding); the backend counts markers with the same detector, stores only the SHA-256 off-laptop, and returns the count; if it disagrees with the camera count, a `check` alert appears on the dashboard.

Phone caveats (plain HTTP over the LAN): the service worker and "install app" only work on HTTPS or localhost, so on the phone use the browser's **Add to Home screen** shortcut and do not depend on the service worker. Browsers block sound until the user taps once, so the Runner page opens with a full-screen "Tap to start shift" button that plays a silent sound and enables beeps. `navigator.vibrate` works on Android Chrome only (no-op on iPhone); use Android phones for the runner.

- [ ] **Step 1: Implement** both pages and the manifest.
- [ ] **Step 2: Verify** on a phone on the same Wi-Fi/hotspot (`vite --host`): Add to Home screen, tap "start shift"; simulator creates a fetch task → phone vibrates within 1 s; Done → task disappears on the dashboard.
- [ ] **Step 3: Commit** `feat: runner and picker PWA`

### Task 9b: What-if simulator (模拟 future scenarios) — OPTIONAL, BUILD LAST

> **Do not start this task on your own.** It is an optional add-on. Build it only after Tasks 1–11 pass a full run, and only when the user says to. Nothing else in the plan depends on it: the `/whatif` route returns 501 and the Simulate link stays hidden until it is built.

**Files:**
- Create: `backend/app/whatif.py`, `backend/tests/test_whatif.py`, `web/src/pages/Simulate.tsx`
- Modify: `backend/app/api.py` (add `POST /whatif`), `backend/app/models.py` (add dataclasses below)

**Interfaces:**
- Consumes: `strategy.plan`, `forecast.rate_per_min`, `Store` snapshot, `config` (`REORDER_LEAD_MIN`, `SIM_FETCH_MIN`, `SIM_MOVE_MIN`).
- Produces:
  - `Scenario(name: str, horizon_min: int = 120, demand_multiplier: dict[str, float] = field(default_factory=dict), extra_waves: list[tuple[int, str, int]] = field(default_factory=list), trolleys_down: list[str] = field(default_factory=list))` — `extra_waves` items are `(minute, sku, cartons)` taken from FORWARD at that minute
  - `SimResult(strategy: str, minutes: list[int], stock: dict[str, list[int]], stockout_minutes: dict[str, int], tasks: list[Task], units_reordered: int, rm_lost: float)` — `stock` keys are `"SKU@FORWARD"`
  - `whatif.run(snapshot: dict, rates: dict[tuple[str, str], float], scenario: Scenario, strategy_name: Literal["none", "tallychain"]) -> SimResult`
  - `whatif.compare(snapshot: dict, rates: dict[tuple[str, str], float], scenario: Scenario) -> dict` with keys `none`, `tallychain`, `delta` (`stockout_minutes`, `rm_saved`, `reorders_avoided`)
  - `whatif.PRESETS: dict[str, Scenario]` — `"raya_promo"` (MILO-24 ×2.0, COKE-24 ×1.5, 120 min), `"month_end"` (all SKUs ×1.3, wave at minute 30: MILO-24 20 cartons), `"trolley_breakdown"` (T3 down, 60 min)
  - `POST /whatif` body `{"preset": str}` or a full `Scenario` → `compare(...)` result

Simulation (deterministic, 1-minute steps, no randomness): demand per minute = live rate × multiplier, accumulated as a fraction and taken as whole cartons. Stock cannot go below 0; each minute at 0 with demand adds to `stockout_minutes` and `rm_lost += demand × unit value`. `none`: when FORWARD stock hits 0, one reorder of `COVER_MIN × rate` cartons arrives after `REORDER_LEAD_MIN`. `tallychain`: every minute call `strategy.plan` on the simulated state; `fetch` completes after `SIM_FETCH_MIN`, `move` after `SIM_MOVE_MIN`, `reorder` after `REORDER_LEAD_MIN`; trolleys in `trolleys_down` cannot be fetched from.

- [ ] **Step 1: Write failing tests**: multiplier 0 for all SKUs → both strategies have zero stockout minutes; snapshot FORWARD MILO 6, rate 1.0/min, idle T3 with 8 MILO, RESERVE MILO 10, preset `raya_promo` → `none.stockout_minutes["MILO-24@FORWARD"] > 0`, `tallychain` value lower, `delta.reorders_avoided >= 1`; same inputs twice → identical results; `trolleys_down=["T3"]` → no `fetch` task from T3 in `tallychain.tasks`.
- [ ] **Step 2: Run** `pytest backend/tests/test_whatif.py -v` → FAIL.
- [ ] **Step 3: Implement** `whatif.py` and the route.
- [ ] **Step 4: Run** all backend tests → PASS.
- [ ] **Step 5: Implement `/simulate` page** (layout and copy: section 4 of the front-end design file): preset dropdown, one slider per SKU (0.5–3.0, step 0.1), horizon select (60/120/240 min), Run button → `POST /whatif`. Show an inline-SVG line chart per selected SKU: FORWARD stock over time, grey line = no action, blue line = TallyChain, red band where stock is 0. KPI tiles: stock-out minutes saved, RM saved, reorders avoided. Below: TallyChain's planned tasks with their simulated minute. "Use this plan now" button calls `POST /strategy/apply`.
- [ ] **Step 6: Verify**: open `/simulate`, choose "Raya promotion", Run; expected: the grey line hits 0 and shows a red band, the blue line stays above 0 or has a shorter band, RM saved > 0.
- [ ] **Step 7: Commit** `feat: what-if scenario simulator`

### Task 10: Hardware swap-in: webcam and board (Day 2 from 10:00)

- [ ] **Step 0:** Place the rack camera (second webcam or a phone on a stand) ~50 cm in front of the racks at mid-rack height, so all three shelf edges of both racks are in frame; run `python -m vision.worker --mode rack --source 1` (or the phone URL) alongside the overhead worker.
- [ ] **Step 1:** Mount the webcam ~110–120 cm above the board (at 90 cm a typical webcam barely covers 120 cm, so corner markers fall off the edge), check that all four corner markers are inside the frame with margin, lamp on, corner markers taped at the four board corners exactly 120 × 75 cm apart.
- [ ] **Step 2:** Run `python -m vision.worker --source 0 --api http://localhost:8000`; verify a trolley at a measured spot (e.g. 60, 37.5) reads within 2 cm. If detection drops, raise the lamp, enlarge carton markers, or lower the camera.
- [ ] **Step 2b (parallax):** the homography is for the board surface; anything raised is shifted outward. Put each trolley marker on top at carton-top height (a small card mast) so the trolley and its cartons shift together; if a carton on a trolley still reads as off-trolley, raise `CARTON_ON_TROLLEY_RADIUS_CM` to 10–12 and retest.
- [ ] **Step 2c:** measure the real rack widths and adjust the `ZONES` x ranges in `config.py` to match the board.
- [ ] **Step 3:** Stack cartons two high at FORWARD; confirm the top carton is detected and the hidden one is not reported missing (Review Focus 2 on real hardware).
- [ ] **Step 4: Commit** any tuned values in `config.py` `chore: tune for venue camera`.

### Task 11: Smart trolley and smart pick face firmware

**Files:**
- Create: `firmware/trolley/trolley.ino`, `firmware/smartface/smartface.ino`, `firmware/secrets.h.example` (Wi-Fi SSID, password, API host; real `secrets.h` is git-ignored)

**Interfaces:**
- Consumes: `POST /trolleys/{id}/button`, `POST /scale`; polls `GET /trolleys/T3/task` every 1 s (not `GET /state`, which is too large for the ESP32).

Trolley (T3): button on GPIO 4 (INPUT_PULLUP, 50 ms debounce) → POST button; LED (RGB on GPIO 25/26/27 with 220 Ω, or WS2812 on GPIO 5): blue = open task, green 2 s = done, off = idle. Backend: button on a trolley with an `accepted` task marks it `done`.
Smart pick face: HX711 DT GPIO 16, SCK GPIO 4; tare at boot; calibration factor set by placing one carton of known grams; POST `{"location":"FORWARD","sku":"MILO-24","grams":...}` every 1 s when the change > 20 g (the load cell sits under one SKU's stack; the SKU is a constant in the sketch). Empty Daiso boxes are too light to weigh reliably: fill each demo carton with the same weight (e.g. 100 g of rice or coins in a bag) so one carton = a clear step. Backend converts grams ÷ carton grams (add `CARTON_GRAMS` per SKU to `config.py`, measured on the day) to a count and uses it as `visible_counts["FORWARD"]` floor for `find_missing`.

- [ ] **Step 1:** Flash trolley firmware; press button → `POST` seen in backend log; task open → LED blue.
- [ ] **Step 2:** Flash smart-face firmware; place 3 cartons → count reads 3; remove the bottom one → count 2 within 2 s while the camera still sees the top carton.
- [ ] **Step 3: Commit** `feat: smart trolley and smart pick face firmware`

### Task 12: Tencent Cloud and 5G (only if Tasks 1–11 pass a full run)

- [ ] **Step 1:** Create a Tencent Cloud Lighthouse instance in the Malaysia region (check current console and pricing first); install Docker; deploy the built `web/dist` and a read-only mirror endpoint.
- [ ] **Step 2:** Add `sync.py` on the laptop: every 2 s POST `GET /state` minus any image data to the cloud mirror over the U Mobile 5G hotspot.
- [ ] **Step 3: Verify:** open the cloud URL on a phone on mobile data; map updates within 3 s of a move on the board.
- [ ] **Step 4: Commit** `feat: cloud mirror over 5G`

### Task 13: Freeze, backup and rehearsal

- [ ] **Step 1:** Code freeze. Tag `git tag demo-v1`.
- [ ] **Step 2:** Record the full 5-minute demo run on video (backup for stage failure).
- [ ] **Step 3:** Rehearse the four acts 10 times with a teammate acting as judge: normal pick; judge takes a carton from FORWARD level 2 → map and rack panel show "−1 MILO-24 from L2"; judge hides a carton from a trolley → missing segment + RM; judge grabs cartons from FORWARD → run-out → "fetch from T3" on runner phone, T3 LED blue, runner moves it, presses button, map green; judge covers a trolley marker → amber "last seen"; T2 stops in the aisle → orange stalled ring and a check task in the strategy panel; only if Task 9b was built: open `/simulate`, run "Raya promotion" and show stock-outs avoided and RM saved.
- [ ] **Step 4:** Rehearse the switch to `python -m sim.simulator --scenario demo` in under 10 seconds.

---

## Team split (non-code, in parallel)

| Person | Tonight | Day 2 |
|---|---|---|
| You | Tasks 1–4, 7, 8 (5–6 if ahead) | Tasks 5, 6, 6b, 9, 10, 11, 13; then 12 and 9b only if time allows and you decide to |
| Teammate A | FMCG interview: one quote, three numbers; problem + business slides; WMS answer | Q&A rehearsal, presenter |
| Teammate B | Print markers (Task 1 Step 5) and floor plan; label cartons by SKU; demo script | Collect hardware at 10:00, build board, runner role |
