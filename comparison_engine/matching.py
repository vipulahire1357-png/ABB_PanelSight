"""Position-aware, order-preserving ferrule correspondence.

Within one row, expected (reference) and observed (inspection) ferrules are each sorted
left-to-right by device-relative centre u. Correspondence is the minimum-cost monotonic
alignment (Needleman-Wunsch style dynamic programme):

    D[i, j] = min( D[i-1, j-1] + C(i, j),     match expected i with observed j (if admissible)
                   D[i-1, j]   + g,           expected i unmatched (missing candidate)
                   D[i, j-1]   + g )          observed j unmatched (extra candidate)

    C(i, j) = (du / (gate_u * pitch))^2 + (dv / (gate_v * height))^2 + w_s * (s / s_max)^2

where du, dv are device-relative centre offsets, pitch is the reference row pitch, height the
median reference ferrule height and s the larger absolute log width/height ratio. Pairs with
|du| > gate_u * pitch or |dv| > gate_v * height are inadmissible (C = inf). Labels are NOT
part of the cost: correspondence is established physically, then labels are verified, so a
swapped pair can never be "repaired" by label matching.

Monotonicity encodes the physical left-to-right order of terminals and prevents crossing
assignments; explicit gaps make missing/extra ferrules local events instead of cascading
index shifts. Complexity O(n*m) time and memory per row (n, m <= a few dozen in practice).
Ties are broken deterministically: match > skip expected > skip observed, then by obs_id order.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import median
from typing import Any

from .config import ComparisonConfig

EPS = 1e-9


@dataclass
class Element:
    obs_id: str
    u: float
    v: float
    wn: float
    hn: float
    label: str | None = None


@dataclass
class Pair:
    expected: Element
    observed: Element
    du_pitch: float
    dv_height: float
    size_log: float
    cost: float
    alternatives: list[dict[str, Any]] = field(default_factory=list)
    margin: float | None = None
    ambiguous: bool = False
    size_inconsistent: bool = False


@dataclass
class RowAlignment:
    pairs: list[Pair]
    unmatched_expected: list[Element]
    unmatched_observed: list[Element]
    pitch: float
    height: float
    total_cost: float
    diagnostics: dict[str, Any]


def row_scale(expected: list[Element], fallback: list[Element], config: ComparisonConfig) -> tuple[float, float, str]:
    """Pitch (in u) and ferrule height (in v) used to normalize distances for one row."""
    source = expected if expected else fallback
    if not source:
        return 0.1, 0.1, "default"
    xs = sorted(e.u for e in source)
    widths = [e.wn for e in source if e.wn > 0]
    heights = [e.hn for e in source if e.hn > 0]
    med_w = median(widths) if widths else 0.1
    med_h = median(heights) if heights else 0.1
    gaps = [b - a for a, b in zip(xs, xs[1:]) if b - a > EPS]
    if gaps:
        pitch = max(min(gaps), config.min_pitch_width_fraction * med_w)
        how = "minimum centre gap of reference row"
    else:
        pitch = config.single_ferrule_pitch_factor * med_w
        how = "single-ferrule fallback (factor x width)"
    if not expected:
        how = "derived from inspection row (no reference ferrules)"
    return max(pitch, 1e-6), max(med_h, 1e-6), how


def _cost(e: Element, o: Element, pitch: float, height: float, config: ComparisonConfig):
    du = (o.u - e.u) / pitch
    dv = (o.v - e.v) / height
    size = 0.0
    if e.wn > 0 and o.wn > 0 and e.hn > 0 and o.hn > 0:
        size = max(abs(math.log(o.wn / e.wn)), abs(math.log(o.hn / e.hn)))
    admissible = abs(du) <= config.gate_pitch_fraction + EPS and abs(dv) <= config.gate_height_fraction + EPS
    c = ((du / config.gate_pitch_fraction) ** 2 + (dv / config.gate_height_fraction) ** 2
         + config.size_weight * (min(size, 3 * config.max_size_log_ratio) / config.max_size_log_ratio) ** 2)
    return (c if admissible else math.inf), du, dv, size


def align_row(expected: list[Element], observed: list[Element], pitch: float, height: float,
              config: ComparisonConfig) -> RowAlignment:
    exp = sorted(expected, key=lambda e: (round(e.u, 9), e.obs_id))
    obs = sorted(observed, key=lambda o: (round(o.u, 9), o.obs_id))
    n, m, g = len(exp), len(obs), config.gap_penalty
    C = [[_cost(exp[i], obs[j], pitch, height, config) for j in range(m)] for i in range(n)]
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    back = [[""] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        D[i][0], back[i][0] = D[i - 1][0] + g, "E"
    for j in range(1, m + 1):
        D[0][j], back[0][j] = D[0][j - 1] + g, "O"
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            options = []
            c = C[i - 1][j - 1][0]
            if math.isfinite(c):
                options.append((D[i - 1][j - 1] + c, 0, "M"))
            options.append((D[i - 1][j] + g, 1, "E"))
            options.append((D[i][j - 1] + g, 2, "O"))
            best = min(options, key=lambda t: (round(t[0], 9), t[1]))
            D[i][j], back[i][j] = best[0], best[2]
    pairs_idx, ue, uo = [], [], []
    i, j = n, m
    while i > 0 or j > 0:
        step = back[i][j]
        if step == "M":
            pairs_idx.append((i - 1, j - 1)); i, j = i - 1, j - 1
        elif step == "E":
            ue.append(i - 1); i -= 1
        else:
            uo.append(j - 1); j -= 1
    pairs_idx.reverse(); ue.reverse(); uo.reverse()

    matched_obs = {jj for _, jj in pairs_idx}
    matched_exp = {ii for ii, _ in pairs_idx}
    pairs: list[Pair] = []
    for ii, jj in pairs_idx:
        c, du, dv, size = C[ii][jj]
        alts = []
        for j2 in range(m):
            if j2 != jj and math.isfinite(C[ii][j2][0]):
                alts.append({"kind": "observed", "obs_id": obs[j2].obs_id, "cost": round(C[ii][j2][0], 4),
                             "matched_elsewhere": j2 in matched_obs})
        for i2 in range(n):
            if i2 != ii and math.isfinite(C[i2][jj][0]):
                alts.append({"kind": "expected", "obs_id": exp[i2].obs_id, "cost": round(C[i2][jj][0], 4),
                             "matched_elsewhere": i2 in matched_exp})
        alts.sort(key=lambda a: (a["cost"], a["obs_id"]))
        margin = (alts[0]["cost"] - c) if alts else None
        ambiguous = margin is not None and margin < config.ambiguity_margin
        pairs.append(Pair(exp[ii], obs[jj], round(du, 4), round(dv, 4), round(size, 4), round(c, 4), alts[:3],
                          None if margin is None else round(margin, 4), ambiguous,
                          size > config.max_size_log_ratio))
    diagnostics = {
        "expected_order": [e.obs_id for e in exp],
        "observed_order": [o.obs_id for o in obs],
        "pairs": [[p.expected.obs_id, p.observed.obs_id] for p in pairs],
    }
    return RowAlignment(pairs, [exp[k] for k in ue], [obs[k] for k in uo], pitch, height, round(D[n][m], 4), diagnostics)


def nearest(e_or_o: Element, others: list[Element], pitch: float) -> tuple[Element | None, float]:
    best, dist = None, math.inf
    for other in sorted(others, key=lambda x: x.obs_id):
        d = abs(other.u - e_or_o.u) / pitch
        if d < dist - EPS:
            best, dist = other, d
    return best, dist
