"""Application-facing observation extraction and reference comparison service."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Optional

from ..config import Settings, load_settings
from ..domain.observation import ObservationDocument
from ..domain.reference import GoldenReference
from .pipeline import InspectionPipeline


@dataclass
class EngineExtraction:
    observation: ObservationDocument
    cropped_image: bytes
    annotated_image: bytes


class InspectionEngine:
    """One engine entry point for reference drafts and actual inspections."""

    def __init__(self, config: Optional[Settings] = None):
        self.config = config or load_settings()

    def _authorize_provider(self) -> None:
        if not self.config.simulated and os.getenv("PANEL_ALLOW_PROVIDER_UPLOAD", "false").lower() != "true":
            raise PermissionError("Live provider uploads require explicit IT authorization.")

    def extract(self, image: Path | bytes, roi: list[int], device_hint: Optional[str] = None,
                context: Optional[dict[str, Any]] = None) -> EngineExtraction:
        """Extract and validate observations without loading a Golden Reference."""
        context = context or {}
        temporary = None
        if isinstance(image, bytes):
            temporary = NamedTemporaryFile(suffix=".png", delete=False)
            temporary.write(image)
            temporary.close()
            image_path = Path(temporary.name)
        else:
            image_path = Path(image)
        try:
            self._authorize_provider()
            pipeline = InspectionPipeline(self.config)
            result = pipeline.extract(
                image_path=image_path, roi=roi, device_hint=device_hint,
                operator_id=str(context.get("operator_id", "local")),
                project_id=str(context.get("project_id", "unassigned")),
                panel_id=str(context.get("panel_id", "unassigned")),
                extraction_id=context.get("extraction_id"), progress=context.get("progress"))
            return EngineExtraction(
                observation=result["observation"], cropped_image=result["cropped_image"],
                annotated_image=result["annotated_image"])
        finally:
            if temporary:
                image_path.unlink(missing_ok=True)

    def inspect(self, image: Path, roi: list[int], reference: GoldenReference,
                context: Optional[dict[str, Any]] = None):
        """Use the same extractor, then compare its output with an approved reference."""
        context = context or {}
        self._authorize_provider()
        pipeline = InspectionPipeline(self.config)
        prep = pipeline.prepare(
            [Path(image)], reference=reference,
            operator_id=str(context.get("operator_id", "local")),
            project_id=str(context.get("project_id", "unassigned")),
            panel_id=str(context.get("panel_id", "unassigned")),
            inspection_id=context.get("extraction_id"),
            rois=[{"image_index": 0, "roi_type": "general", "bbox": roi}],
            device_hint=context.get("device_hint"))
        return pipeline.run(prep, export=False, progress=context.get("progress"))
