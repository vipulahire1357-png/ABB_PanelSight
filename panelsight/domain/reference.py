"""Golden Reference model, loading, validation, normalization and hashing."""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..utils.fsutil import canonical_json, sha256_text

_DASHES = {"\u2010", "\u2011", "\u2012", "\u2013", "\u2014", "\u2212", "\uFE63", "\uFF0D"}


class ReferenceError_(ValueError):
    """Invalid or unusable Golden Reference."""


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["approved", "draft", "demo_unapproved"]
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    document_ref: Optional[str] = None
    notes: Optional[str] = None

    @model_validator(mode="after")
    def _approved_fields(self) -> "Approval":
        if self.status == "approved" and not (self.approved_by and self.approved_at and self.document_ref):
            raise ValueError("approved references require approved_by, approved_at and document_ref")
        return self


class Normalization(BaseModel):
    """Explicit, reference-controlled normalization applied identically to expected and detected text.
    No character substitutions (e.g. O->0) are ever performed."""
    model_config = ConfigDict(extra="forbid")
    unicode_nfkc: bool = True
    whitespace: Literal["remove_all", "trim", "keep"] = "remove_all"
    case_sensitive: bool = True
    unify_dashes: bool = True


class DeviceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_type: str
    type_marking: Optional[str] = Field(None, description="Printed type text expected on the device, if verifiable")
    device_id_label: str = Field(description="Exact printed device identification label")


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position: int = Field(ge=1, description="1-based physical position in the row reading order")
    terminal_id: Optional[str] = Field(None, description="Explicit terminal identity; null if not specified")
    expected_ferrule: str


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_id: str
    roi_type: Literal["upper_terminal_row", "lower_terminal_row"]
    reading_order: Literal["left_to_right", "right_to_left"]
    terminal_identity_basis: Literal["terminal_marking", "none"]
    expected_orientation: Optional[Literal["UPRIGHT", "ROTATED_90", "ROTATED_180", "ROTATED_270"]] = None
    required_checks: list[Literal["ferrule_label", "terminal_assignment", "sequence", "orientation"]]
    positions: list[Position] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "Row":
        nums = [p.position for p in self.positions]
        if sorted(nums) != list(range(1, len(nums) + 1)):
            raise ValueError(f"row {self.row_id}: positions must be 1..N without gaps")
        if "terminal_assignment" in self.required_checks:
            if self.terminal_identity_basis != "terminal_marking":
                raise ValueError(f"row {self.row_id}: terminal_assignment requires terminal_identity_basis=terminal_marking")
            if any(not p.terminal_id for p in self.positions):
                raise ValueError(f"row {self.row_id}: terminal_assignment requires terminal_id on every position")
        if "orientation" in self.required_checks and not self.expected_orientation:
            raise ValueError(f"row {self.row_id}: orientation check requires expected_orientation")
        labels = [p.expected_ferrule for p in self.positions]
        if len(set(labels)) != len(labels):
            raise ValueError(f"row {self.row_id}: duplicate expected ferrule labels")
        tids = [p.terminal_id for p in self.positions if p.terminal_id]
        if len(set(tids)) != len(tids):
            raise ValueError(f"row {self.row_id}: duplicate terminal_id")
        return self


class GoldenReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["panelsight.reference.v1"]
    reference_id: str = Field(min_length=1, max_length=64)
    revision: str = Field(min_length=1, max_length=32)
    title: str = ""
    approval: Approval
    device: DeviceSpec
    normalization: Normalization = Field(default_factory=Normalization)
    rows: list[Row] = Field(min_length=1)
    required_coverage: list[Literal["device", "device_id", "upper_terminal_row", "lower_terminal_row"]]

    @model_validator(mode="after")
    def _rows(self) -> "GoldenReference":
        ids = [r.row_id for r in self.rows]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate row_id")
        types = [r.roi_type for r in self.rows]
        if len(set(types)) != len(types):
            raise ValueError("each roi_type may be used by only one row")
        for r in self.rows:
            if r.roi_type not in self.required_coverage:
                raise ValueError(f"row {r.row_id}: {r.roi_type} must be listed in required_coverage")
        return self

    @property
    def is_approved(self) -> bool:
        return self.approval.status == "approved"

    @property
    def is_demo(self) -> bool:
        return self.approval.status == "demo_unapproved"

    def content_hash(self) -> str:
        return sha256_text(canonical_json(self.model_dump(mode="json")))

    def normalize(self, text: Optional[str]) -> Optional[str]:
        if text is None:
            return None
        n = self.normalization
        if n.unicode_nfkc:
            text = unicodedata.normalize("NFKC", text)
        if n.unify_dashes:
            text = "".join("-" if ch in _DASHES else ch for ch in text)
        if n.whitespace == "remove_all":
            text = "".join(text.split())
        elif n.whitespace == "trim":
            text = text.strip()
        if not n.case_sensitive:
            text = text.upper()
        return text

    def row_for(self, roi_type: str) -> Optional[Row]:
        return next((r for r in self.rows if r.roi_type == roi_type), None)

    def structural_context(self) -> str:
        """Context shared by all crops. Deliberately excludes expected labels (blind transcription)."""
        lines = [f"Reference {self.reference_id} rev {self.revision}. Device type: {self.device.device_type}."]
        for r in self.rows:
            lines.append(f"Row '{r.row_id}' ({r.roi_type}): {len(r.positions)} ferrule positions, "
                         f"reading order {r.reading_order.replace('_', ' ')}.")
        lines.append("Expected label values are intentionally withheld; transcribe only what is printed.")
        return "\n".join(lines)


def load_reference(path: Path, app_mode: str = "demo") -> GoldenReference:
    path = Path(path)
    if not path.is_file():
        raise ReferenceError_(f"Golden Reference not found: {path}")
    if path.stat().st_size > 2_000_000:
        raise ReferenceError_("Golden Reference file too large (>2 MB)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        ref = GoldenReference.model_validate(data)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ReferenceError_(f"Invalid Golden Reference {path.name}: {exc}") from None
    if app_mode == "production" and not ref.is_approved:
        raise ReferenceError_(f"Production mode rejects unapproved reference {ref.reference_id} "
                              f"(approval status: {ref.approval.status}).")
    return ref


def export_json_schema() -> dict:
    return GoldenReference.model_json_schema()
