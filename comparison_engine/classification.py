"""Swap / permutation analysis and overall status aggregation."""
from __future__ import annotations

from collections import defaultdict

from .schemas import ComparisonStatus


def find_relocations(wrong: list, expected_index: dict[str, list], position_status: dict) -> tuple[list[list], dict]:
    """Analyse confirmed wrong-label positions.

    wrong: positions (objects with .key, .observed_label) whose observed label is reliable and
           differs from the expected label.
    expected_index: label -> list of position keys that expect this label (all rows).
    position_status: key -> current status string.

    Returns (cycles, notes):
      cycles: lists of position keys forming a permutation cycle (len 2 = swap); every member
              holds a label that belongs to the next member.
      notes:  key -> dict(diagnostics) for non-cycle positions (misplaced / repeated label).
    """
    wrong_keys = {p.key for p in wrong}
    edge: dict = {}
    notes: dict = {}
    for p in sorted(wrong, key=lambda x: x.key):
        targets = [k for k in expected_index.get(p.observed_label, []) if k != p.key]
        if not targets:
            notes[p.key] = {"relation": "label_not_expected_anywhere"}
        elif len(targets) > 1:
            notes[p.key] = {"relation": "label_expected_at_multiple_positions", "candidates": sorted(targets)}
        else:
            target = targets[0]
            if position_status.get(target) == "MATCH":
                notes[p.key] = {"relation": "duplicates_label_of_matched_position", "target": target}
            else:
                edge[p.key] = target
    cycles, seen = [], set()
    for start in sorted(edge):
        if start in seen:
            continue
        path, node = [], start
        while node in edge and node not in path and node not in seen:
            path.append(node)
            node = edge[node]
        if node in path:
            cycle = path[path.index(node):]
            if all(k in wrong_keys for k in cycle) and len(cycle) >= 2:
                cycles.append(cycle)
        seen.update(path)
    in_cycle = {k for c in cycles for k in c}
    for key, target in edge.items():
        if key not in in_cycle:
            notes[key] = {"relation": "label_belongs_to_other_position", "target": target,
                          "target_status": position_status.get(target)}
    return cycles, notes


def aggregate(errors: int, defects: int, reviews: int) -> ComparisonStatus:
    """Priority: integrity ERROR > confirmed defect FAIL > unresolved uncertainty REVIEW > PASS."""
    if errors:
        return ComparisonStatus.ERROR
    if defects:
        return ComparisonStatus.FAIL
    if reviews:
        return ComparisonStatus.REVIEW
    return ComparisonStatus.PASS


def status_reason(status: ComparisonStatus, defects: int, reviews: int, errors: int) -> str:
    if status is ComparisonStatus.ERROR:
        return f"Comparison could not be performed reliably: {errors} evidence/processing error(s)."
    if status is ComparisonStatus.FAIL:
        extra = f"; {reviews} additional review issue(s) retained" if reviews else ""
        return f"{defects} confirmed manufacturing mismatch(es){extra}."
    if status is ComparisonStatus.REVIEW:
        return f"No confirmed defect, but {reviews} unresolved uncertainty issue(s) prevent PASS."
    return "All expected device, device ID and ferrule evidence matched reliably."
