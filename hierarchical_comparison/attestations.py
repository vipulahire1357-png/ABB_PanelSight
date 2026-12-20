"""Explicitly verified absence evidence: panelsight.absence_attestation.v1.

Phase 3 can confirm an empty device-label area, but it has no task that confirms an
empty terminal connection or an absent device. A confirmed MISSING_FERRULE or
MISSING_DEVICE therefore requires an administrator attestation bound to the exact
inspection image, inspection perception, Golden Reference version and slot model.
An attestation records a human statement; its digest detects modification but does
not authenticate the author. Authorization must be enforced by the application.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from spatial_engine.schemas import sha256_json

ATTESTATION_SCHEMA = "panelsight.absence_attestation.v1"


class AbsenceAttestation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)

    schema_version: Literal["panelsight.absence_attestation.v1"] = ATTESTATION_SCHEMA
    kind: Literal["ferrule_slot", "device_label", "device"]
    target_id: str = Field(min_length=1, max_length=200,
                           description="Reference slot ID, or reference device key for label/device kinds")
    inspection_id: str = Field(min_length=1)
    inspection_image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    inspection_perception_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reference_id: str = Field(min_length=1)
    reference_version: str = Field(min_length=1)
    reference_model_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    region_px: tuple[int, int, int, int]
    statement: Literal["expected_area_visible_and_empty"] = "expected_area_visible_and_empty"
    method: Literal["administrator_visual_review"] = "administrator_visual_review"
    verified_by: str = Field(min_length=1, max_length=200)
    verified_at: str = Field(min_length=1, max_length=64)
    attestation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _check(self):
        x0, y0, x1, y1 = self.region_px
        if min(self.region_px) < 0 or x0 >= x1 or y0 >= y1:
            raise ValueError("Attestation region must be a positive-area pixel box")
        if not self.verified_by.strip() or not self.verified_at.strip():
            raise ValueError("Attestation reviewer and date must be nonblank")
        return self

    def content_sha256(self) -> str:
        return sha256_json(self.model_dump(mode="json", exclude={"attestation_sha256"}))

    def verify_integrity(self) -> bool:
        return self.content_sha256() == self.attestation_sha256


def create_absence_attestation(**fields) -> AbsenceAttestation:
    """Build a sealed attestation. For administrator tooling and tests; never called by the engine."""
    draft = AbsenceAttestation.model_validate({**fields, "attestation_sha256": "0" * 64})
    return draft.model_copy(update={"attestation_sha256": draft.content_sha256()})
