"""Module B - deterministic multi-device correspondence.

Geometry establishes physical correspondence using projected position, size and neighbour
arrangement. A Hungarian assignment gives the one-to-one
matching. OCR labels are reported only as corroboration, so swapped or wrong labels
remain detectable. Matches are never forced: an assignment without a reliable global
alignment, within the acceptance cost and with a sufficient margin is AMBIGUOUS.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .alignment import DeviceGeom, Similarity
from .assignment import assign
from .schemas import AlignmentResult, CostBreakdown
from .text import normalize


@dataclass
class Pairing:
    ref: DeviceGeom | None
    insp: DeviceGeom | None
    status: str
    reliable: bool
    cost: CostBreakdown | None = None
    margin: float | None = None
    reasons: list[str] = field(default_factory=list)
    label_corroboration: str = "unavailable"


def _neighbours(points: list[tuple[float, float, float, float]], idx: int) -> tuple:
    """points: (cx, cy, h, w). Nearest left/right neighbour sharing the same vertical band."""
    cx, cy, h, _ = points[idx]
    left = right = None
    for j, (x, y, hh, _) in enumerate(points):
        if j == idx or abs(y - cy) > 0.5 * max(h, hh):
            continue
        if x < cx and (left is None or x > points[left][0]):
            left = j
        if x > cx and (right is None or x < points[right][0]):
            right = j
    return left, right


def match_devices(ref: list[DeviceGeom], insp: list[DeviceGeom], sim: Similarity | None,
                  alignment: AlignmentResult, cfg) -> list[Pairing]:
    if sim is None or not ref or not insp:
        out = [Pairing(r, None, "unmatched_reference", False, reasons=["no_alignment"]) for r in ref]
        out += [Pairing(None, i, "unmatched_inspection", False, reasons=["no_alignment"]) for i in insp]
        return out
    proj = []
    for r in ref:
        px, py = sim.point(r.cx, r.cy)
        proj.append((px, py, sim.scale * r.h, sim.scale * r.w))
    ipts = [(i.cx, i.cy, i.h, i.w) for i in insp]
    rn = [_neighbours(proj, k) for k in range(len(ref))]
    inn = [_neighbours(ipts, k) for k in range(len(insp))]
    costs: list[list[float | None]] = []
    breakdown: dict[tuple[int, int], CostBreakdown] = {}
    for a, r in enumerate(ref):
        row = []
        width = sim.scale * r.w
        for b, i in enumerate(insp):
            pos = math.hypot(proj[a][0] - i.cx, proj[a][1] - i.cy) / width
            size = abs(math.log(i.w / width)) + abs(math.log(i.h / (sim.scale * r.h)))
            if pos > cfg.position_gate or size > cfg.size_gate:
                row.append(None)
                continue
            neigh = 0.0
            for side in (0, 1):
                rj, ij = rn[a][side], inn[b][side]
                if rj is None and ij is None:
                    continue
                if rj is None or ij is None:
                    neigh += 0.5
                    continue
                dr = ((proj[rj][0] - proj[a][0]) / width, (proj[rj][1] - proj[a][1]) / width)
                di = ((ipts[ij][0] - i.cx) / width, (ipts[ij][1] - i.cy) / width)
                neigh += min(1.0, math.hypot(dr[0] - di[0], dr[1] - di[1]))
            neigh /= 2.0
            mismatch = 1.0 if r.device_type != i.device_type else 0.0
            # Device type is a diagnostic hint. Physical correspondence and the
            # required ID and wiring observations determine the classification.
            total = cfg.weight_position * pos + cfg.weight_size * size + cfg.weight_neighbours * neigh
            breakdown[(a, b)] = CostBreakdown(position=round(pos, 6), size=round(size, 6), neighbours=round(neigh, 6),
                                              type_mismatch=mismatch, total=round(total, 6))
            row.append(round(total, 9))
        costs.append(row)
    pairs = assign(costs, cfg.unmatched_cost)
    matched_a, matched_b, out = set(), set(), []
    for a, b in pairs:
        cost = costs[a][b]
        alts = [costs[a][j] for j in range(len(insp)) if j != b and costs[a][j] is not None]
        alts += [costs[k][b] for k in range(len(ref)) if k != a and costs[k][b] is not None]
        margin = round(min(alts) - cost, 6) if alts else None
        reasons = []
        if not alignment.reliable:
            reasons.append("unreliable_alignment")
        if cost > cfg.accept_cost:
            reasons.append("cost_above_acceptance")
        if margin is not None and margin < cfg.min_margin:
            reasons.append("insufficient_margin")
        reliable = not reasons
        r, i = ref[a], insp[b]
        corr = "unavailable"
        if r.label_reliable and i.label_reliable and normalize(r.label_text) and normalize(i.label_text):
            corr = "agrees" if normalize(r.label_text) == normalize(i.label_text) else "disagrees"
        out.append(Pairing(r, i, "matched" if reliable else "ambiguous", reliable, breakdown[(a, b)], margin,
                           reasons, corr))
        matched_a.add(a)
        matched_b.add(b)
    for a, r in enumerate(ref):
        if a not in matched_a:
            out.append(Pairing(r, None, "unmatched_reference", False,
                               reasons=["no_feasible_inspection_device" if all(c is None for c in costs[a])
                                        else "assignment_left_unmatched"]))
    for b, i in enumerate(insp):
        if b not in matched_b:
            out.append(Pairing(None, i, "unmatched_inspection", False,
                               reasons=["no_feasible_reference_device" if all(costs[a][b] is None for a in range(len(ref)))
                                        else "assignment_left_unmatched"]))
    return out
