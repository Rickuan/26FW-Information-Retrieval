"""Query expansion composer, runner, and `qe` CLI (T05-04, T05-07).

This module combines normalized `orig` and `expansion` term distributions with
`lambda` (`final = lam * orig + (1 - lam) * expansion`) and exposes the `qe`
subcommand (`llm-generate`, `rocchio`, `rm3`, `run`).
"""

from __future__ import annotations

import math
from typing import Mapping


def _validate_weights(weights: Mapping[str, float], name: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for term, raw_w in weights.items():
        if not isinstance(term, str) or not term:
            raise ValueError(f"{name} contains empty or non-string term: {term!r}")
        if isinstance(raw_w, bool) or not isinstance(raw_w, (int, float)):
            raise ValueError(f"{name}[{term!r}] must be numeric, got {raw_w!r}")
        w = float(raw_w)
        if not math.isfinite(w) or w < 0.0:
            raise ValueError(f"{name}[{term!r}] must be finite and non-negative, got {w!r}")
        if w > 0.0:
            out[term] = w
    return out


def compose(
    orig: Mapping[str, float],
    expansion: Mapping[str, float],
    lam: float,
) -> dict[str, float]:
    """Compose `final = lam * orig + (1 - lam) * expansion`.

    If either distribution is empty, returns a copy of the non-empty one (avoiding
    weight collapse when a query has no feedback results or no original terms).
    """
    if isinstance(lam, bool) or not isinstance(lam, (int, float)) or not math.isfinite(lam):
        raise ValueError(f"lam must be a finite number in [0, 1], got {lam!r}")
    lam_f = float(lam)
    if not (0.0 <= lam_f <= 1.0):
        raise ValueError(f"lam must be in [0, 1], got {lam_f}")

    orig_clean = _validate_weights(orig, "orig")
    exp_clean = _validate_weights(expansion, "expansion")

    if not orig_clean and not exp_clean:
        return {}
    if not exp_clean:
        return dict(sorted(orig_clean.items()))
    if not orig_clean:
        return dict(sorted(exp_clean.items()))

    one_minus = 1.0 - lam_f
    merged: dict[str, float] = {}
    for term in set(orig_clean) | set(exp_clean):
        val = lam_f * orig_clean.get(term, 0.0) + one_minus * exp_clean.get(term, 0.0)
        if val > 0.0:
            merged[term] = val
    return dict(sorted(merged.items()))
