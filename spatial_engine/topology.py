"""Device-specific terminal topology profiles.

Profiles describe structural rules only. They never contain sample identifiers or
terminal counts, never infer terminal counts from ferrule text suffixes, and never
assume that an upper terminal has an observable lower counterpart.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TopologyProfile:
    name: str
    device_types: tuple[str, ...]
    description: str
    rows_independent: bool = True
    paired_rows_assumed: bool = False
    multiple_ferrules_per_slot: bool = True
    max_positions_per_row: int = 64


TERMINAL_BLOCK = TopologyProfile(
    "terminal_block_group", ("terminal_block",),
    "Logical terminal block group with a variable number of positions. Upper and lower rows are "
    "modelled independently; physical separators and verified geometry define positions.")
MCB = TopologyProfile(
    "mcb_logical_device", ("mcb",),
    "Single- or multipole MCB modelled as one logical device. Integrated poles are separate "
    "terminal positions inside the device, never separate devices.")
FUSE_HOLDER = TopologyProfile(
    "independent_fuse_holder", ("fuse",),
    "Each independently installed holder is its own logical device with its own slot model. "
    "The number of connections per row is not fixed by the profile.")
GENERIC = TopologyProfile("generic_device", ("other", "unknown"),
                          "Unsupported device type; slots are provisional at most.")

PROFILES = {t: p for p in (TERMINAL_BLOCK, MCB, FUSE_HOLDER, GENERIC) for t in p.device_types}


def topology_for(device_type: str) -> TopologyProfile:
    return PROFILES.get(device_type, GENERIC)


def row_asymmetry(upper_count: int, lower_count: int, profile: TopologyProfile) -> bool:
    """Informational only: rows are independent, so asymmetry is never an error."""
    return profile.rows_independent and upper_count != lower_count and upper_count > 0 and lower_count > 0
