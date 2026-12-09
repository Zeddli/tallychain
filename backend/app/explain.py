"""Plain-language explanation of a strategy plan.

Deterministic Python computes every number; this module only turns the
already-computed plan into words. Default is a template; if TALLY_LLM_URL is
set, the plan JSON is POSTed there and its text returned, falling back to the
template on any error or after 3 s. An LLM never changes a quantity.
"""

import os
from dataclasses import asdict

import httpx

from backend.app.models import StrategyPlan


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


def explain_whatif(before_params: dict, after_params: dict, before: dict, after: dict) -> str:
    """Plain-language what-if summary: LLM hook when TALLY_LLM_URL is set,
    rule-based English otherwise. The LLM never changes a number."""
    url = os.environ.get("TALLY_LLM_URL")
    if url:
        try:
            r = httpx.post(
                url,
                json={
                    "before_params": before_params,
                    "after_params": after_params,
                    "before": before,
                    "after": after,
                },
                timeout=3.0,
            )
            r.raise_for_status()
            return r.text
        except Exception:
            pass  # any error or timeout falls back to the template
    return _whatif_template(before_params, after_params, before, after)
