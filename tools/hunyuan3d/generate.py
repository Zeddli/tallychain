"""Generate 3D models (.glb) from prepared prop images using Tencent's hosted
Hunyuan3D-2.1 Hugging Face Space (ZeroGPU).

Why hosted: Hunyuan3D 2.1 needs 10-29 GB of GPU memory; this laptop has a
4 GB RTX 2050, so we call the Space "tencent/Hunyuan3D-2.1" through
gradio_client instead of running the model locally.

Usage (from the repo root):
    .venv3d/bin/python -m tools.hunyuan3d.generate [--only rack,trolley,carton]
        [--texture/--no-texture] [--force] [--retries N]

Outputs (never deleted unless --force):
    web/public/models3d/<name>.glb   mesh
    web/public/models3d/<name>.json  sidecar metadata
    web/public/models3d/index.json   manifest consumed by web/preview3d.html

The Space's API is discovered at runtime via client.view_api(); endpoints and
parameters are matched by name (image, steps, guidance, seed, octree
resolution, remove background, texture), not by position.

Set HF_TOKEN in the environment if you have a Hugging Face token (raises
ZeroGPU quotas). The models produced here are NOT used by the dashboard.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PREPARED_DIR = HERE / "prepared"
OUT_DIR = REPO / "web" / "public" / "models3d"
SPACE_ID = "tencent/Hunyuan3D-2.1"

MESH_EXTS = {".glb", ".obj", ".ply", ".stl", ".mtl"}
EXT_PRIORITY = [".glb", ".obj", ".ply", ".stl", ".mtl"]

IMAGE_PARAM = re.compile(r"image|img|photo", re.IGNORECASE)
MESH_PARAM = re.compile(r"mesh|\bglb\b|glb_|3d_?model|model_?3d|model_path", re.IGNORECASE)
# settings we may want to set, matched by parameter name, first match wins
SETTING_PATTERNS = [
    ("steps", re.compile(r"step", re.IGNORECASE)),
    ("guidance", re.compile(r"guidance", re.IGNORECASE)),
    ("seed", re.compile(r"seed", re.IGNORECASE)),
    ("octree_resolution", re.compile(r"octree", re.IGNORECASE)),
    ("resolution", re.compile(r"resolution|voxel", re.IGNORECASE)),
    ("remove_background", re.compile(r"remove_?background|rembg", re.IGNORECASE)),
    ("texture", re.compile(r"^texture$|texture_?enabled|with_?texture", re.IGNORECASE)),
]


class SpaceError(RuntimeError):
    """Raised when the Space fails in a way the user can act on."""


# ---------------------------------------------------------------- api discovery

def param_names(endpoint: dict) -> list[str]:
    return [p.get("parameter_name", "") for p in endpoint.get("parameters", [])]


def find_endpoints(api: dict) -> tuple[list[str], list[str]]:
    """Return (shape_endpoints, texture_endpoints).

    Shape endpoints take an image input; texture endpoints take a mesh input.
    With Hunyuan3D 2.1 there are two steps; older Spaces do everything in one.
    """
    named = api.get("named_endpoints") or api.get("unnamed_endpoints") or {}
    shape_eps: list[str] = []
    mesh_eps: list[str] = []
    for route, ep in named.items():
        names = param_names(ep)
        has_image = any(IMAGE_PARAM.search(n) for n in names)
        has_mesh = any(MESH_PARAM.search(n) for n in names)
        if has_mesh:
            mesh_eps.append(route)
        elif has_image:
            shape_eps.append(route)
    return shape_eps, mesh_eps


def build_params(
    endpoint: dict,
    image_path: Path | None = None,
    mesh_path: Path | None = None,
    values: dict | None = None,
) -> tuple[dict, dict]:
    """Map our settings onto this endpoint's parameters by name.

    Returns (kwargs for client.predict, log of what we set for the sidecar).
    """
    values = values or {}
    kwargs: dict = {}
    log: dict = {}
    used_settings: set[str] = set()

    for pname in param_names(endpoint):
        if IMAGE_PARAM.search(pname) and image_path is not None:
            kwargs[pname] = _file_value(image_path)
            log[pname] = f"file:{image_path.name}"
        elif MESH_PARAM.search(pname) and mesh_path is not None:
            kwargs[pname] = _file_value(mesh_path)
            log[pname] = f"file:{mesh_path.name}"
        else:
            for setting, pattern in SETTING_PATTERNS:
                if setting in used_settings:
                    continue
                if pattern.search(pname) and values.get(setting) is not None:
                    kwargs[pname] = values[setting]
                    log[pname] = values[setting]
                    used_settings.add(setting)
                    break
    return kwargs, log


def _file_value(path: Path):
    """Wrap a path for gradio_client (handle_file when available)."""
    try:
        from gradio_client import handle_file

        return handle_file(str(path))
    except ImportError:
        return str(path)


def make_client():
    from gradio_client import Client

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    for token_kw in ("hf_token", "token"):
        try:
            return Client(SPACE_ID, **{token_kw: token}) if token else Client(SPACE_ID)
        except TypeError:
            continue
    return Client(SPACE_ID)


# ---------------------------------------------------------------- output parsing

def collect_files(obj, found: list[Path]) -> None:
    if isinstance(obj, str):
        p = Path(obj)
        if p.suffix.lower() in MESH_EXTS and p.exists():
            found.append(p)
    elif isinstance(obj, dict):
        for v in obj.values():
            collect_files(v, found)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            collect_files(v, found)


def pick_mesh(paths: list[Path]) -> Path | None:
    if not paths:
        return None

    def rank(p: Path) -> int:
        return EXT_PRIORITY.index(p.suffix.lower())

    return sorted(paths, key=rank)[0]


# ---------------------------------------------------------------- error handling

def classify_error(exc: Exception) -> str:
    low = str(exc).lower()
    if "quota" in low or ("gpu" in low and ("limit" in low or "exceed" in low)):
        return "quota"
    if "queue is full" in low or "too many" in low or "busy" in low:
        return "queue"
    return "error"


def friendly_message(kind: str, exc: Exception) -> str:
    base = f"Hunyuan3D Space call failed ({kind}): {exc}"
    if kind == "quota":
        return (
            base
            + "\nZeroGPU quota exhausted. Options: wait for the quota window to reset, "
            "set HF_TOKEN in the environment for higher quotas, or re-run later:\n"
            "    .venv3d/bin/python -m tools.hunyuan3d.generate"
        )
    if kind == "queue":
        return (
            base
            + "\nThe Space queue is full. Re-run the same command in a few minutes:\n"
            "    .venv3d/bin/python -m tools.hunyuan3d.generate"
        )
    return base + "\nCheck https://huggingface.co/spaces/tencent/Hunyuan3D-2.1 is RUNNING, then retry."


# ---------------------------------------------------------------- main flow

def generate_one(
    client,
    api: dict,
    shape_eps: list[str],
    mesh_eps: list[str],
    src: Path,
    args,
) -> tuple[Path, list[str], dict]:
    """Run one prop through the Space. Returns (mesh_path, routes_used, params_log)."""
    values = {
        "steps": args.steps,
        "guidance": args.guidance,
        "seed": args.seed,
        "octree_resolution": args.resolution,
        "resolution": args.resolution,
        "remove_background": True,
    }
    if not shape_eps:
        raise SpaceError(
            f"no image input endpoint found in {SPACE_ID}'s API; "
            "the Space layout may have changed"
        )
    named = api.get("named_endpoints") or {}
    shape_route = shape_eps[0]
    shape_values = dict(values)
    if args.texture and not mesh_eps:
        # single-endpoint space: request texturing directly if it has a flag
        shape_values["texture"] = True
    kwargs, log = build_params(
        named.get(shape_route, {}), image_path=src, mesh_path=None, values=shape_values,
    )
    routes = [shape_route]
    result = client.predict(**kwargs, api_name=shape_route)

    found: list[Path] = []
    collect_files(result, found)
    mesh = pick_mesh(found)

    if mesh_eps and args.texture:
        # 2.1 style: texturing is a second call that takes the shape's mesh
        if mesh is None:
            raise SpaceError(
                f"shape step returned no mesh file (got {result!r}); cannot run texture step"
            )
        tex_route = mesh_eps[0]
        kwargs2, log2 = build_params(
            named.get(tex_route, {}), mesh_path=mesh, values=values,
        )
        log.update(log2)
        routes.append(tex_route)
        result = client.predict(**kwargs2, api_name=tex_route)
        found = []
        collect_files(result, found)
        textured = pick_mesh(found)
        if textured is not None:
            mesh = textured

    if mesh is None:
        raise SpaceError(
            f"no mesh file (.glb/.obj/...) in the Space's response: {result!r}"
        )
    return mesh, routes, log


def write_manifest() -> None:
    models = []
    for jf in sorted(OUT_DIR.glob("*.json")):
        if jf.name == "index.json":
            continue
        try:
            models.append(json.loads(jf.read_text()))
        except json.JSONDecodeError:
            print(f"[warn] ignoring malformed sidecar {jf}")
    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "models": models,
    }
    (OUT_DIR / "index.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Generate prop 3D models via the hosted Hunyuan3D-2.1 Space"
    )
    ap.add_argument(
        "--only", default="",
        help="comma-separated names (default: every prepared/*.png)",
    )
    ap.add_argument(
        "--texture", action=argparse.BooleanOptionalAction, default=True,
        help="run the texture step when the Space exposes one (default on)",
    )
    ap.add_argument("--force", action="store_true",
                    help="overwrite existing outputs (default: never delete)")
    ap.add_argument("--retries", type=int, default=2,
                    help="retries on queue errors (quota errors are never retried)")
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--guidance", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--resolution", type=int, default=256,
                    help="octree resolution (256 is the safe default)")
    args = ap.parse_args()

    prepared = sorted(p for p in PREPARED_DIR.glob("*.png"))
    if not prepared:
        raise SystemExit(
            f"no images in {PREPARED_DIR}; run first:\n"
            "    .venv3d/bin/python -m tools.hunyuan3d.prepare"
        )
    names = [n.strip() for n in args.only.split(",") if n.strip()] or [
        p.stem for p in prepared
    ]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"connecting to Space {SPACE_ID} ...")
    client = make_client()
    api = client.view_api(return_format="dict")
    shape_eps, mesh_eps = find_endpoints(api)
    print(f"endpoints: shape={shape_eps or '-'} texture={mesh_eps or '-'} "
          f"texture_step={'on' if args.texture else 'off'}")

    ok, failed = 0, 0
    for name in names:
        src = PREPARED_DIR / f"{name}.png"
        if not src.exists():
            print(f"[skip] {name}: no prepared image at {src}")
            continue
        dest = OUT_DIR / f"{name}.glb"
        if dest.exists() and not args.force:
            print(f"[skip] {name}: {dest} already exists (use --force to overwrite)")
            continue

        print(f"[gen] {name} <- {src.name} ...")
        t0 = time.time()
        try:
            for attempt in range(1, args.retries + 2):
                try:
                    mesh, routes, log = generate_one(
                        client, api, shape_eps, mesh_eps, src, args,
                    )
                    break
                except SpaceError:
                    raise
                except Exception as exc:
                    kind = classify_error(exc)
                    if kind == "quota" or attempt > args.retries:
                        raise SpaceError(friendly_message(kind, exc)) from exc
                    wait = 15 * attempt
                    print(f"      {kind} error, retry {attempt}/{args.retries} in {wait}s ...")
                    time.sleep(wait)
        except SpaceError as exc:
            print(f"[fail] {name}: {exc}", file=sys.stderr)
            failed += 1
            continue
        seconds = round(time.time() - t0, 1)

        shutil.copyfile(mesh, dest)
        meta = {
            "name": name,
            "source_image": str(src.relative_to(REPO)),
            "endpoint": routes,
            "params": log,
            "seconds": seconds,
            "file_size_bytes": dest.stat().st_size,
            "model_file": dest.name,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        (OUT_DIR / f"{name}.json").write_text(json.dumps(meta, indent=2) + "\n")
        write_manifest()
        print(f"[ok] {name}: {dest} ({meta['file_size_bytes']} bytes, {seconds}s)")
        ok += 1

    print(f"\ndone: {ok} generated, {failed} failed -> {OUT_DIR}")
    print("preview: https://localhost:5173/preview3d.html (dev server) or web/preview3d.html")
    if failed:
        sys.exit(2)


if __name__ == "__main__":
    main()
