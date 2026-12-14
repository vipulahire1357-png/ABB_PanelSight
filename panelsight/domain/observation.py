"""Canonical, reference-independent observation contract for all extraction workflows."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


ObservationState = Literal["READABLE", "UNREADABLE", "NOT_VISIBLE", "NOT_A_FERRULE"]
ObjectClass = Literal[
    "device", "device_id_label", "terminal", "terminal_label", "ferrule", "ferrule_label", "other"
]
AssociationState = Literal["OBSERVED", "INFERRED", "ADMIN_CONFIRMED", "UNVERIFIED", "REJECTED"]


class ObservationImage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_id: str
    file_name: str
    sha256: str
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    coordinate_space: Literal["oriented_source_pixels"] = "oriented_source_pixels"
    exif_orientation_applied: bool = True
    quality: Optional[dict[str, Any]] = None


class ObservationROI(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roi_id: str
    image_id: str
    roi_type: str
    bbox_xyxy_px: list[StrictInt] = Field(min_length=4, max_length=4)
    source: str = "manual"


class CoordinateTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    crop_id: str
    image_id: str
    source_bbox_xyxy_px: list[StrictInt] = Field(min_length=4, max_length=4)
    scale: float = Field(gt=0)
    sent_size_px: list[int] = Field(min_length=2, max_length=2)


class ObservationEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_id: str
    crop_id: str
    candidate_id: str
    bbox_xyxy_px: list[StrictInt] = Field(min_length=4, max_length=4)
    mark: int = Field(ge=1)


class ObservedObject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    object_id: str
    candidate_id: str
    image_id: str
    object_class: ObjectClass
    ocr_text: Optional[str] = None
    status: ObservationState
    orientation: Literal["UPRIGHT", "ROTATED_90", "ROTATED_180", "ROTATED_270", "UNKNOWN"] = "UNKNOWN"
    terminal_label: Optional[str] = None
    bbox_xyxy_px: list[StrictInt] = Field(min_length=4, max_length=4)
    evidence: list[ObservationEvidence] = Field(default_factory=list)
    uncertainty: Optional[str] = None


class ObjectAssociation(BaseModel):
    """A relationship candidate; its state records the evidence level explicitly."""
    model_config = ConfigDict(extra="forbid")
    association_id: str
    relation: Literal["ferrule_to_terminal", "device_to_device_id", "other"]
    source_object_id: str
    target_object_id: Optional[str] = None
    target_label: Optional[str] = None
    state: AssociationState = "UNVERIFIED"
    basis: Optional[str] = None
    evidence: list[ObservationEvidence] = Field(default_factory=list)


class ObservationDocument(BaseModel):
    """Stable v1 schema shared by reference drafts and worker inspections."""
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["panelsight.observation.v1"] = "panelsight.observation.v1"
    engine_version: str
    extraction_id: str
    created_at: datetime
    completed_at: datetime
    images: list[ObservationImage] = Field(min_length=1)
    rois: list[ObservationROI] = Field(min_length=1)
    coordinate_transforms: list[CoordinateTransform] = Field(default_factory=list)
    device_hint: Optional[str] = None
    device_identity: Optional[str] = None
    objects: list[ObservedObject] = Field(default_factory=list)
    associations: list[ObjectAssociation] = Field(default_factory=list)
    coverage: Literal["COMPLETE", "PARTIAL", "UNKNOWN"] = "UNKNOWN"
    issues: list[str] = Field(default_factory=list)
    provider: str
    model: str
    simulated: bool = False
    timings: dict[str, float] = Field(default_factory=dict)
    request_metrics: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_coordinates_and_links(self) -> "ObservationDocument":
        images = {image.image_id: image for image in self.images}
        if len(images) != len(self.images):
            raise ValueError("duplicate observation image id")
        rois = {roi.roi_id: roi for roi in self.rois}
        if len(rois) != len(self.rois):
            raise ValueError("duplicate observation ROI id")
        for roi in self.rois:
            image = images.get(roi.image_id)
            if image is None:
                raise ValueError(f"ROI {roi.roi_id} refers to an unknown image")
            x1, y1, x2, y2 = roi.bbox_xyxy_px
            if not (0 <= x1 < x2 <= image.width_px and 0 <= y1 < y2 <= image.height_px):
                raise ValueError(f"ROI {roi.roi_id} is outside its source image")
        for transform in self.coordinate_transforms:
            image = images.get(transform.image_id)
            x1, y1, x2, y2 = transform.source_bbox_xyxy_px
            if image is None or not (0 <= x1 < x2 <= image.width_px and 0 <= y1 < y2 <= image.height_px):
                raise ValueError(f"crop transform {transform.crop_id} is outside its source image")
        object_ids = set()
        for obj in self.objects:
            if obj.object_id in object_ids:
                raise ValueError(f"duplicate observation object id: {obj.object_id}")
            object_ids.add(obj.object_id)
            image = images.get(obj.image_id)
            x1, y1, x2, y2 = obj.bbox_xyxy_px
            if image is None or not (0 <= x1 < x2 <= image.width_px and 0 <= y1 < y2 <= image.height_px):
                raise ValueError(f"object {obj.object_id} has a box outside its source image")
            for evidence in obj.evidence:
                if evidence.image_id not in images:
                    raise ValueError("object evidence refers to an unknown image")
            if not any(roi.image_id == obj.image_id for roi in self.rois):
                raise ValueError(f"object {obj.object_id} is not mapped to a selected ROI")
        for link in self.associations:
            if link.source_object_id not in object_ids:
                raise ValueError(f"association source does not exist: {link.source_object_id}")
            if link.target_object_id and link.target_object_id not in object_ids:
                raise ValueError(f"association target does not exist: {link.target_object_id}")
        return self
