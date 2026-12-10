# Hunyuan3D 2.1 prop-model pipeline

Turns photos of our real props (storage rack, trolley, carton cube) into 3D
models (.glb) with **Tencent Hunyuan3D 2.1**, plus a standalone preview page.

**Nothing here is wired into the dashboard.** The generated models are
reference assets for review only; using them in the web app is a separate,
explicitly approved decision.

## Why the hosted Space

Hunyuan3D 2.1 needs **10-29 GB of GPU memory**. This laptop has a 4 GB
RTX 2050, so we cannot run the model locally. Instead we call Tencent's
hosted Hugging Face Space [`tencent/Hunyuan3D-2.1`](https://huggingface.co/spaces/tencent/Hunyuan3D-2.1)
(ZeroGPU) through `gradio_client`.

## Pipeline

```
tools/hunyuan3d/inputs/*.png     raw prop photos (add your own; not committed)
tools/hunyuan3d/crops.json       crop boxes per prop (x, y, w, h in pixels)
tools/hunyuan3d/prepare.py       crop -> trim white margins -> pad to square on
                                 white -> upscale to 1024x1024 (Lanczos)
tools/hunyuan3d/prepared/*.png   images sent to the Space
tools/hunyuan3d/generate.py      calls the Space, saves web/public/models3d/
                                 <name>.glb + sidecar JSON + index.json manifest
web/preview3d.html               standalone preview page (dev server only)
web/src-preview3d/main.tsx       preview page entry (separate from web/src)
```

## Commands

```bash
# 1. one-time setup (separate venv; NOT .venv)
python3 -m venv .venv3d                       # already created at the repo root
.venv3d/bin/pip install -r tools/hunyuan3d/requirements.txt

# 2. crop + pad the photos (offline, local only)
.venv3d/bin/python -m tools.hunyuan3d.prepare
#    optional: --only rack,trolley,carton  --size 1024

# 3. generate the meshes via the hosted Space (network, consumes quota)
.venv3d/bin/python -m tools.hunyuan3d.generate --only rack,trolley,carton
#    options: --no-texture  --force  --retries N  --seed 42  --resolution 256
#    set HF_TOKEN in the environment for higher ZeroGPU quotas

# 4. preview (needs the normal dev server running on :5173)
#    open https://localhost:5173/preview3d.html
```

Crop boxes in `crops.json` only need to be roughly right: `prepare.py` trims
near-white margins after cropping. Outputs are never deleted unless you pass
`--force`; each generation writes a sidecar `<name>.json` (source image,
endpoint, params, seconds, file size) and rebuilds `index.json`, which the
preview page reads.

Quota/queue errors are reported with a clear message and retried
(`--retries`, queue only - quota errors are never retried).

## License note

Tencent Hunyuan 3D 2.1 Community License: the hosted Space may **not** be used
by entities in the **EU, UK, or South Korea**, and is limited to organizations
with **fewer than 1 million monthly active users**. We are based in Malaysia
and well under the MAU threshold, so internal use is fine. Keep the models
internal; do not redistribute the Space's outputs commercially without
checking the license first.

## Tests

```bash
.venv/bin/pytest -q tools/hunyuan3d/test_prepare.py   # crop/pad logic, no network
```
