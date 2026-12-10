# TallyChain

**Every carton in the warehouse, accounted for: on the rack, on the trolley, or flagged missing.**

TallyChain tracks FMCG stock in a small warehouse with a camera and ArUco stickers.
It shows the floor as a live 3D map, raises a shortage alert when a pick face runs
low, and uses AI to turn the alert into a replenishment plan. A simulator lets a
manager test a floor change, such as one more trolley, before spending money on it.

Built for AI NXT 2026 (Challenge 03), using Tencent CodeBuddy.

## Features

- **Live 3D warehouse.** Racks, shelf levels, cartons and trolleys in three.js,
  updated over a WebSocket.
- **Phone scanning.** The `/scan` page reads a carton sticker with the phone camera,
  identifies the product and assigns it to a trolley. The carton leaves the rack and
  appears on the trolley.
- **Warehouse-wide stock.** A per-SKU table across every rack plus cartons on
  trolleys, so the total always matches.
- **Shortage alerts.** Rack A (the pick face) is watched against a floor per SKU,
  and Rack B is the reserve.
- **AI replenishment plan.** The plan moves stock from the reserve to the pick face.
  The explanation is written by Tencent AI through the CodeBuddy CLI. If no AI is
  available, a built-in rule-based explanation is used.
- **What-if simulator.** Replays a shift on the current floor and a proposed floor
  side by side, as animated floor plans with a playback bar, charts and
  before/after metrics.
- **Camera tracking.** An ESP32-S3 camera streams to a Python worker that detects
  ArUco markers with OpenCV.

## Tencent technology

| Where | What |
|---|---|
| Whole build | Developed with **Tencent CodeBuddy** |
| AI explanations (`backend/app/explain.py`) | **Tencent CodeBuddy CLI**. Uses Hunyuan models automatically when the account has them |
| Optional (`OPENROUTER_API_KEY`) | **Tencent Hunyuan** (`tencent/hy4-flash`) via OpenRouter |
| `tools/hunyuan3d/` | **Tencent Hunyuan3D 2.1**: photo of a real prop to a 3D model, via Tencent's hosted Space. Separate, not used by the dashboard |

## Architecture

```
ESP32-S3 camera --MJPEG--> vision/worker.py (OpenCV ArUco) --HTTP--> backend (FastAPI :8000)
Phone /scan page ---------------------------------------HTTPS-->        |  REST + WebSocket
                                                                         v
                                           web/ (Vite + React + three.js) dashboard, what-if
```

| Folder | Contents |
|---|---|
| `backend/` | FastAPI app: state store, scan, alerts, replenishment, what-if API, AI explanations, tests |
| `web/` | React dashboard, 3D map, phone scan page, what-if simulator, Playwright e2e tests |
| `vision/` | Camera worker: ArUco detection, floor scale, rack levels |
| `sim/` | Headless shift simulator behind the what-if page |
| `firmware/` | ESP32 sketches (load-cell scale + trolley node) |
| `ml/` | Self-labelling YOLOv8n pipeline: ArUco markers auto-label camera frames for training. Separate from the live app |
| `tools/hunyuan3d/` | Hunyuan3D 2.1 prop-model pipeline and a standalone preview page. Separate from the live app |

## Run it

Requirements: Python 3.11+, Node 20+.

```bash
python -m venv .venv
.venv/bin/pip install fastapi "uvicorn[standard]" python-multipart "opencv-contrib-python>=4.8" numpy httpx pytest
.venv/bin/python -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

```bash
cd web && npm install && npx vite --host
```

Open `https://localhost:5173/dashboard`. The phone scan page is
`https://<laptop-ip>:5173/scan`. HTTPS is needed for the phone camera: put a
self-signed `cert.pem`/`key.pem` in `web/.cert/`.

Camera (optional):

```bash
.venv/bin/python -m vision.worker --source http://<esp32-s3-ip>:81/stream --api http://localhost:8000
```

AI explanations use the logged-in `codebuddy` CLI if it is installed. Set
`TALLY_AI_CLI=0` to turn it off, or set `OPENROUTER_API_KEY` for Hunyuan via
OpenRouter.

## Tests

```bash
.venv/bin/pytest -q                  # backend, simulator, vision, ml
cd web && npx tsc --noEmit -p . && npx playwright test   # types + browser e2e
```

## Honest limits

- Product identity comes from ArUco stickers, not from recognising the product
  itself. The `ml/` YOLO pipeline is the path toward marker-free detection, but no
  trained model is shipped.
- Trolley movement on the dashboard is driven by scans and the camera. The trolleys
  carry no sensors of their own yet.
- The simulator is a simplified queue model, meant for comparing setups rather than
  predicting exact numbers.
