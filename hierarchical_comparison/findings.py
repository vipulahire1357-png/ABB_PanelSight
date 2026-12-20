"""Deterministic finding registry. Identical underlying evidence yields one finding ID."""
from __future__ import annotations

import hashlib
import json

from .schemas import CATEGORY_OF, Finding

_ORDER = {"error": 0, "defect": 1, "review": 2}


class FindingRegistry:
    def __init__(self) -> None:
        self._items: dict[str, Finding] = {}

    def add(self, code: str, reason_code: str, message: str, *, evidence: str | None = None, **fields) -> str:
        category = CATEGORY_OF[code]
        evidence = evidence or {"defect": "confirmed", "error": "integrity", "review": "suspected"}[category]
        for key in ("slot_ids", "expected_obs_ids", "observed_obs_ids"):
            if key in fields:
                fields[key] = sorted(dict.fromkeys(fields[key]))
        ident = json.dumps([code, reason_code, fields.get("reference_device_obs_id"), fields.get("inspection_device_obs_id"),
                            fields.get("row"), fields.get("slot_ids"), fields.get("expected_obs_ids"),
                            fields.get("observed_obs_ids")], sort_keys=True, default=str)
        fid = f"F-{code}-{hashlib.sha256(ident.encode()).hexdigest()[:12]}"
        if fid not in self._items:
            self._items[fid] = Finding(finding_id=fid, code=code, category=category, evidence=evidence,
                                       reason_code=reason_code, message=message, **fields)
        return fid

    def get(self, fid: str) -> Finding:
        return self._items[fid]

    def link(self, fid: str, related: str) -> None:
        f = self._items[fid]
        if related != fid and related not in f.related_finding_ids:
            self._items[fid] = f.model_copy(update={"related_finding_ids": sorted([*f.related_finding_ids, related])})

    def category(self, fid: str) -> str:
        return self._items[fid].category

    def sorted(self) -> list[Finding]:
        return sorted(self._items.values(), key=lambda f: (_ORDER[f.category], f.code, f.finding_id))
