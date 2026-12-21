"""Deterministic finding registry. Identical underlying evidence yields one finding ID."""
from __future__ import annotations

import hashlib
import json
import logging

from pydantic import BaseModel
from inspection_engine.issue_policy import operator_category, operator_finding

from .schemas import CATEGORY_OF, Finding
from .schemas_v3 import ESSENTIAL_DEFECTS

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
        f = self._items[fid]
        category = operator_category(f.code, f.category)
        return "incomplete" if category == "review" or f.code == "WRONG_DEVICE_TYPE" else category

    def operator_ids(self, ids):
        return [i for i in ids if i in self._items and self.category(i) != "diagnostic"]

    def diagnostics(self):
        return [f for f in self._items.values() if not operator_finding(f) or self.category(f.finding_id) == "incomplete"]

    def clean_references(self, value):
        """Remove technical IDs from the public result tree before schema validation."""
        if isinstance(value, BaseModel):
            updates = {}
            for name in type(value).model_fields:
                child = getattr(value, name)
                if name in ("finding_ids", "related_finding_ids"):
                    updates[name] = self.operator_ids(child)
                elif isinstance(child, (BaseModel, list, tuple)):
                    updates[name] = self.clean_references(child)
            return value.model_copy(update=updates)
        if isinstance(value, list):
            return [self.clean_references(v) for v in value]
        if isinstance(value, tuple):
            return tuple(self.clean_references(v) for v in value)
        return value

    def log_diagnostics(self):
        for f in self.diagnostics():
            logging.getLogger(__name__).debug("Comparison diagnostic %s", f.model_dump(mode="json"))

    def sorted(self) -> list[Finding]:
        result = []
        aliases = {"WRONG_DEVICE_LABEL": "WRONG_DEVICE_ID", "SWAPPED_DEVICE_LABELS": "WRONG_DEVICE_ID",
                   "FERRULE_WRONG_DEVICE": "WRONG_TERMINAL_POSITION", "FERRULE_WRONG_ROW": "WRONG_TERMINAL_POSITION"}
        for f in self._items.values():
            category = self.category(f.finding_id)
            if category == "diagnostic":
                continue
            code = aliases.get(f.code, f.code)
            if category == "incomplete" or (category == "defect" and code not in ESSENTIAL_DEFECTS):
                result.append(f.model_copy(update={"code": "INSPECTION_INCOMPLETE", "category": "incomplete",
                    "evidence": "uncertain", "supporting_evidence": {**f.supporting_evidence, "diagnostic_code": f.code}}))
            else:
                result.append(f.model_copy(update={"code": code}))
        return sorted(result, key=lambda f: ({"error": 0, "defect": 1, "incomplete": 2}[f.category], f.code, f.finding_id))
