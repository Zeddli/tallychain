"""Plain-language explanation of a strategy plan.

Deterministic Python computes every number; this module only turns the
already-computed plan into words. Default is a template; Tencent Hunyuan
(OpenAI-compatible API, HUNYUAN_API_KEY) polishes the wording when
configured, falling back to the template on any error or after 15 s. An LLM
never changes a quantity.
"""

import os
import pwd
import subprocess
import threading
from dataclasses import asdict

import httpx

from backend.app.models import StrategyPlan

HUNYUAN_TIMEOUT_S = 25.0
_HUNYUAN_SYSTEM = (
    "You are a concise warehouse operations assistant. Explain the given "
    "plan or result in 2-3 short sentences for a shop-floor dashboard. "
    "Never change, add or round any number; use the quantities exactly as "
    "given. Plain English, no markdown."
)


def _hunyuan_settings() -> dict:
    """Tencent Hunyuan endpoint. Either Tencent Cloud (HUNYUAN_API_KEY) or
    Tencent Hunyuan through OpenRouter (OPENROUTER_API_KEY,
    model tencent/hy4-flash, override with OPENROUTER_MODEL). Both are OpenAI-compatible. With no key
    set this returns an empty key and nothing is called."""
    if os.environ.get("HUNYUAN_API_KEY"):
        return {
            "api_key": os.environ["HUNYUAN_API_KEY"],
            "base_url": os.environ.get(
                "HUNYUAN_BASE_URL", "https://api.hunyuan.cloud.tencent.com/v1"
            ).rstrip("/"),
            "model": os.environ.get("HUNYUAN_MODEL", "hunyuan-turbos-latest"),
        }
    if os.environ.get("OPENROUTER_API_KEY"):
        return {
            "api_key": os.environ["OPENROUTER_API_KEY"],
            "base_url": "https://openrouter.ai/api/v1",
            "model": os.environ.get("OPENROUTER_MODEL", "tencent/hy4-flash"),
        }
    return {"api_key": "", "base_url": "", "model": ""}


def _hunyuan_chat(prompt: str) -> str | None:
    """One Hunyuan chat call; None when no key is set or anything fails
    (the caller falls back to the rule-based text silently)."""
    s = _hunyuan_settings()
    if not s["api_key"]:
        return None
    try:
        r = httpx.post(
            f"{s['base_url']}/chat/completions",
            headers={"Authorization": f"Bearer {s['api_key']}"},
            json={
                "model": s["model"],
                "messages": [
                    {"role": "system", "content": _HUNYUAN_SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.3,
            },
            timeout=HUNYUAN_TIMEOUT_S,
        )
        r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"]
        return text.strip() or None
    except Exception:
        return None


# --- Tencent CodeBuddy CLI ------------------------------------------------
# No Hunyuan API key? The backend asks the CodeBuddy CLI (already logged in
# on this laptop) instead. Hunyuan ("hy3") is used when the account has it;
# otherwise the account's default CodeBuddy model. TALLY_AI_CLI=0 disables it.
CODEBUDDY_BIN = os.environ.get(
    "CODEBUDDY_BIN",
    "/home/zhijian/.nvm/versions/node/v24.10.0/bin/codebuddy",
)
CODEBUDDY_TIMEOUT_S = 25.0
_cb_model = {"name": os.environ.get("TALLY_CB_MODEL", "default-model")}


def _cli_enabled() -> bool:
    return os.environ.get("TALLY_AI_CLI", "1") != "0" and os.path.exists(CODEBUDDY_BIN)


def _cli_env() -> dict:
    env = dict(os.environ)
    try:
        env["HOME"] = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        pass
    env["PATH"] = os.path.dirname(CODEBUDDY_BIN) + os.pathsep + env.get("PATH", "")
    return env


def _codebuddy_run(prompt: str, model: str, timeout: float) -> str | None:
    try:
        r = subprocess.run(
            [CODEBUDDY_BIN, "-p", "--model", model, "--tools", "", prompt],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd="/tmp",
            env=_cli_env(),
        )
    except Exception:
        return None
    out = (r.stdout or "").strip()
    if r.returncode != 0 or not out or "service info not found" in out:
        return None
    return out


def _codebuddy_chat(prompt: str) -> tuple[str, str] | None:
    """(text, source) from the CodeBuddy CLI, None on any failure."""
    if not _cli_enabled():
        return None
    model = _cb_model["name"]
    text = _codebuddy_run(f"{_HUNYUAN_SYSTEM}\n\n{prompt}", model, CODEBUDDY_TIMEOUT_S)
    if not text:
        return None
    return text, ("hunyuan" if model.startswith("hy") else "codebuddy")


def probe_codebuddy_hunyuan() -> None:
    """Background check at startup: switch to Hunyuan if the account has it."""
    if not _cli_enabled() or "TALLY_CB_MODEL" in os.environ:
        return

    def run() -> None:
        if _codebuddy_run("Reply with OK.", "hy3", 30.0):
            _cb_model["name"] = "hy3"

    threading.Thread(target=run, daemon=True).start()


def _ai_chat(prompt: str) -> tuple[str, str] | None:
    """Hunyuan API (when a key is set), else the CodeBuddy CLI."""
    text = _hunyuan_chat(prompt)
    if text:
        return text, "hunyuan"
    return _codebuddy_chat(prompt)


def _template(plan: StrategyPlan) -> str:
    if not plan.actions:
        return "Nothing needs moving right now."
    parts = list(plan.reasons)
    b = plan.score_before
    a = plan.score_after
    parts.append(
        f"Stock-out risk {b['stockout_risk_min']:.0f} min → "
        f"{a['stockout_risk_min']:.0f} min; RM at risk "
        f"{b['rm_at_risk']:.0f} → {a['rm_at_risk']:.0f}."
    )
    return " ".join(parts)


def explain(plan: StrategyPlan) -> str:
    url = os.environ.get("TALLY_LLM_URL")
    if url:
        try:
            r = httpx.post(url, json=asdict(plan), timeout=3.0)
            r.raise_for_status()
            return r.text
        except Exception:
            pass  # any error or timeout falls back to the template
    return _template(plan)


def _replenish_template(summary: str, steps: list[str]) -> str:
    """Rule-based fallback text for the replenishment plan."""
    if not steps:
        return summary
    return f"{summary}. " + " ".join(steps) + "."


def explain_replenish(summary: str, steps: list[str], shortages: list[dict]) -> tuple[str, str]:
    """Replenishment explanation via Hunyuan, rule-based fallback.

    Returns (text, source); source is "hunyuan" only when the response
    actually came from Hunyuan, else "rules"."""
    if steps:
        stock = "; ".join(
            f"{s['sku']} at {s['rack']}: {s['count']} on hand, floor {s['floor']}"
            for s in shortages
        )
        prompt = (
            f"Stock situation: {summary}. Per-SKU stock: {stock}. "
            f"Planned steps: {'; '.join(steps)}. "
            "Explain briefly why this replenishment plan makes sense."
        )
        got = _ai_chat(prompt)
        if got:
            return got
    return _replenish_template(summary, steps), "rules"


def _whatif_template(
    before_params: dict, after_params: dict, before: dict, after: dict
) -> str:
    """Short rule-based English summary of the deltas (the LLM fallback)."""
    parts: list[str] = []
    dt = after_params["trolleys"] - before_params["trolleys"]
    if dt and before["avg_wait_s"] != after["avg_wait_s"]:
        word = "trolley" if abs(dt) == 1 else "trolleys"
        action = "Adding" if dt > 0 else "Removing"
        verb = "cuts" if after["avg_wait_s"] < before["avg_wait_s"] else "raises"
        parts.append(
            f"{action} {abs(dt)} {word} {verb} average wait from "
            f"{before['avg_wait_s']:.0f} s to {after['avg_wait_s']:.0f} s"
        )
    dc = after_params["cameras"] - before_params["cameras"]
    if dc and before["missed_detections"] != after["missed_detections"]:
        parts.append(
            f"{dc} more camera{'s' if dc != 1 else ''} drop missed detections "
            f"from {before['missed_detections']:.0f} to {after['missed_detections']:.0f}"
        )
    if before["stockouts"] != after["stockouts"]:
        diff = after["stockouts"] - before["stockouts"]
        if diff < 0:
            parts.append(f"removes {-diff} stockout{'s' if -diff != 1 else ''}")
        else:
            parts.append(f"adds {diff} stockout{'s' if diff != 1 else ''}")
    if not parts:
        return "The change makes no meaningful difference to wait, stockouts or detections."
    return ". ".join(part[0].upper() + part[1:] for part in parts) + "."


def explain_whatif(
    before_params: dict, after_params: dict, before: dict, after: dict
) -> tuple[str, str]:
    """Plain-language what-if summary: Hunyuan when HUNYUAN_API_KEY is set,
    rule-based English otherwise. Returns (text, source). The LLM never
    changes a number."""
    deltas = {k: after[k] - before[k] for k in before if k in after}
    prompt = (
        f"What-if comparison for a warehouse. Before: {before_params}. "
        f"After: {after_params}. Metrics before: {before}. Metrics after: "
        f"{after}. Deltas: {deltas}. Explain in 2-3 short sentences what "
        "the change does to the shift."
    )
    got = _ai_chat(prompt)
    if got:
        return got
    return _whatif_template(before_params, after_params, before, after), "rules"
