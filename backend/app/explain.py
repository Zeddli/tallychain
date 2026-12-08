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
