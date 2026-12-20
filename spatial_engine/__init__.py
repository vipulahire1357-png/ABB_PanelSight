"""ABB PanelSight Phase 2 - Spatial Intelligence Engine.

AI for visual perception. Mathematics and geometry for spatial association. Golden
References for expected terminal topology. Deterministic programming for verification.
Humans for unresolved uncertainty. Operates offline; makes no ABBY requests.
"""
from .config import SPATIAL_CONFIG_VERSION, SpatialConfig, load_spatial_config
from .engine import (
    SpatialAssociationEngine, analyze_spatial, load_spatial_evidence, perception_sha256, save_spatial_evidence,
    verify_spatial_source,
)
from .exceptions import IntegrityError, ReferenceMismatchError, SpatialConfigError, SpatialError, SpatialInputError
from .schemas import (
    ACCEPTED_STATUSES, SPATIAL_ALGORITHM_VERSION, SPATIAL_SCHEMA_VERSION, AssociationStatus, FerruleAssociation,
    SpatialEvidence,
)
from .slot_localization import check_reference, localize_ferrule, localize_inspection, project_slots
from .slot_schemas import (
    SLOT_SCHEMA_VERSION, AdminSlotDefinition, ReferenceIdentity, SlotLocalizationResult, TerminalSlotModel,
    VerifiedTerminalGeometry,
)
from .terminal_slots import generate_terminal_slot_model


def load_terminal_slot_model(source) -> TerminalSlotModel:
    """Load a slot model from a path or mapping and verify its integrity hash."""
    from pydantic import ValidationError
    from .io import read_json

    try:
        data = source if isinstance(source, dict) else read_json(source)
        model = TerminalSlotModel.model_validate(data)
    except (ValidationError, TypeError, ValueError) as exc:
        raise SpatialInputError("Invalid panelsight.terminal_slots.v1 evidence") from exc
    if not model.verify_integrity():
        raise IntegrityError("Terminal slot model content does not match its integrity hash")
    return model


__version__ = "0.2.0"

__all__ = [
    "ACCEPTED_STATUSES", "AdminSlotDefinition", "AssociationStatus", "FerruleAssociation", "IntegrityError",
    "ReferenceIdentity", "ReferenceMismatchError", "SLOT_SCHEMA_VERSION", "SPATIAL_ALGORITHM_VERSION",
    "SPATIAL_CONFIG_VERSION", "SPATIAL_SCHEMA_VERSION", "SlotLocalizationResult", "SpatialAssociationEngine",
    "SpatialConfig", "SpatialConfigError", "SpatialError", "SpatialEvidence", "SpatialInputError",
    "TerminalSlotModel", "VerifiedTerminalGeometry", "analyze_spatial", "check_reference",
    "generate_terminal_slot_model", "load_spatial_config", "load_spatial_evidence", "load_terminal_slot_model",
    "localize_ferrule", "localize_inspection", "perception_sha256", "project_slots", "save_spatial_evidence",
    "verify_spatial_source", "__version__",
]
