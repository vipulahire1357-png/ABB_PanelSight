"""Shared helpers for Phase 4 comparison tests (synthetic, offline)."""
from __future__ import annotations

import copy

from comparison_engine import ComparisonConfig, ComparisonEngine, ComparisonOptions
from comparison_engine import synthetic as syn

ENGINE = ComparisonEngine()


def spec(**kw) -> syn.Spec:
    s = syn.default_spec()
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def variant(fn) -> syn.Spec:
    s = copy.deepcopy(syn.default_spec())
    fn(s)
    return s


def compare(case: syn.Case, config: ComparisonConfig | None = None, **options):
    engine = ENGINE if config is None else ComparisonEngine(config)
    return engine.compare(*case.args(), options=ComparisonOptions(**options))


def codes(items) -> list[str]:
    return [i.code for i in items]


def diagnostic_codes(items) -> list[str]:
    return [i.diagnostics.get("technical_code", i.diagnostics.get("diagnostic_code", i.code)) for i in items]


def position(result, row: str, index: int):
    return next(p for p in getattr(result, row) if p.position_index == index)


def statuses(result, row: str) -> list[str]:
    return [p.status for p in getattr(result, row)]
