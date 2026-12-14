"""Authorized human review (append-only; never overwrites the automated result)."""
from __future__ import annotations

import uuid

from ..domain.models import HumanReview
from ..utils.ids import utc_now, validate_identifier


class ReviewNotAuthorized(PermissionError):
    pass


def record_review(db, settings, inspection_id: str, reviewer_id: str, reason: str, disposition: str) -> HumanReview:
    reviewer_id = validate_identifier(reviewer_id, "reviewer ID")
    res = db.load_result(inspection_id)
    if res is None:
        raise KeyError(f"Unknown inspection {inspection_id}")
    authorized = reviewer_id in settings.authorized_reviewers
    if settings.app_mode == "production" and not authorized:
        raise ReviewNotAuthorized(f"Reviewer {reviewer_id} is not in AUTHORIZED_REVIEWERS.")
    if res.simulated:
        authorized = False  # simulated inspections can never yield an authorized quality disposition
    rv = HumanReview(review_id="REV-" + uuid.uuid4().hex[:12].upper(), inspection_id=inspection_id,
                     reviewer_id=reviewer_id, reviewed_at=utc_now(), reason=reason.strip(),
                     disposition=disposition, authorized=authorized, simulated=res.simulated)
    db.add_review(rv)
    if res.output_dir:
        from pathlib import Path
        from ..utils.fsutil import atomic_write_json, unique_path
        out = Path(res.output_dir)
        if out.is_dir():
            atomic_write_json(unique_path(out / "reviews" / f"{rv.review_id}.json"), rv.model_dump(mode="json"))
    return rv
