"""Conservative label comparison.

Ferrule labels and device IDs are electrical identifiers: exact string equality is the default
(case, hyphens, leading zeros, prefixes, suffixes and inner spaces are significant). Only outer
whitespace is ignored because Phase 1 already strips it. No fuzzy similarity is ever used to
accept a different identifier: "-BAR1-11" and "-BAR1-17" are different wires.

OCR-confusable differences (O/0, I/1, S/5, B/8, ...) are detected only to route an
AI-read mismatch to REVIEW instead of a confirmed defect; they never cause acceptance.
"""
from __future__ import annotations

import re
from typing import Iterable

from .config import ComparisonConfig


def normalize_identifier(value: str | None, case_sensitive: bool = True) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    return value if case_sensitive else value.casefold()


def labels_equal(a: str | None, b: str | None, case_sensitive: bool = True) -> bool:
    na, nb = normalize_identifier(a, case_sensitive), normalize_identifier(b, case_sensitive)
    return na is not None and na == nb


def ocr_confusable(expected: str | None, observed: str | None, pairs: Iterable[tuple[str, str]]) -> bool:
    """True if the strings differ only by single-character OCR-confusable substitutions."""
    if not expected or not observed:
        return False
    e, o = expected.strip(), observed.strip()
    if e == o or len(e) != len(o):
        return False
    groups: dict[str, set[str]] = {}
    for a, b in pairs:
        for x, y in ((a, b), (b, a), (a.lower(), b), (b, a.lower()), (a.upper(), b), (b, a.upper())):
            groups.setdefault(x, set()).add(y)
    for ce, co in zip(e, o):
        if ce == co:
            continue
        if co not in groups.get(ce, set()):
            return False
    return True


def _norm_name(value: str) -> str:
    return " ".join(value.replace("_", " ").split()).casefold()


def _acronym(value: str) -> str:
    words = [w for w in re.split(r"[^0-9A-Za-z]+", value) if w]
    return "".join(w[0] for w in words).casefold() if len(words) >= 2 else ""


def canonical_device_name(value: str | None, config: ComparisonConfig) -> str | None:
    if value is None or not value.strip():
        return None
    key = _norm_name(value) if config.device_name_case_insensitive else " ".join(value.split())
    for canonical, aliases in config.device_aliases.items():
        for alias in [canonical, *aliases]:
            akey = _norm_name(alias) if config.device_name_case_insensitive else " ".join(alias.split())
            if akey == key:
                return _norm_name(canonical) if config.device_name_case_insensitive else canonical
    return key


def compare_device_names(expected: str | None, observed: str | None, config: ComparisonConfig) -> tuple[str, str, str | None, str | None]:
    """Return (outcome, reason, normalized_expected, normalized_observed).

    outcome: "match" | "mismatch" | "possible_equivalent" | "unavailable".
    """
    ne, no = canonical_device_name(expected, config), canonical_device_name(observed, config)
    if ne is None or no is None:
        return "unavailable", "device name missing", ne, no
    if ne == no:
        return "match", "names equal after conservative normalization/approved aliases", ne, no
    e_tokens, o_tokens = set(ne.split()), set(no.split())
    if (_acronym(expected or "") and _acronym(expected or "") == no.replace(" ", "")) or \
            (_acronym(observed or "") and _acronym(observed or "") == ne.replace(" ", "")):
        return "possible_equivalent", "one name is the acronym of the other but no approved alias exists", ne, no
    if (e_tokens and o_tokens and (e_tokens < o_tokens or o_tokens < e_tokens)):
        return "possible_equivalent", "one name is a token subset of the other but no approved alias exists", ne, no
    return "mismatch", "names differ and no approved alias relates them", ne, no
