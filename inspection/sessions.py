"""Session progress and aggregate status rules."""
from django.utils import timezone

from .models import Inspection, InspectionSession

FINAL_VERDICTS = {"PASS", "FAIL", "REVIEW", "ERROR"}


def session_summary(session):
    requirements = list(session.requirements.select_related("reference", "reference__project"))
    devices = []
    counts = {"PASS": 0, "FAIL": 0, "REVIEW": 0, "ERROR": 0, "PENDING": 0, "RUNNING": 0}
    for requirement in requirements:
        latest = Inspection.objects.filter(session=session, reference=requirement.reference).order_by("-created_at").first()
        verdict = latest.verdict if latest else "PENDING"
        if verdict not in counts:
            verdict = "PENDING"
        counts[verdict] += 1
        devices.append({"requirement": requirement, "inspection": latest, "verdict": verdict,
                        "complete": verdict in FINAL_VERDICTS})
    required = sum(1 for item in requirements if item.required)
    done = sum(1 for item in devices if item["requirement"].required and item["complete"])
    pending = required - done
    if pending:
        overall = "IN_PROGRESS" if session.status == InspectionSession.Status.IN_PROGRESS else "REVIEW"
        aggregate_verdict = "REVIEW"
    elif not requirements:
        overall, aggregate_verdict = "COMPLETED_WITH_ATTENTION", "REVIEW"
    elif counts["FAIL"] or counts["REVIEW"] or counts["ERROR"]:
        overall, aggregate_verdict = "COMPLETED_WITH_ATTENTION", "REVIEW"
    else:
        overall, aggregate_verdict = "COMPLETED", "PASS"
    return {
        "devices": devices, "required_count": required, "completed_count": done,
        "pending_count": pending, "counts": counts, "overall_state": overall,
        "overall_verdict": aggregate_verdict,
    }


def refresh_session_status(session, finish_incomplete=False):
    summary = session_summary(session)
    if summary["pending_count"] == 0:
        session.status = (InspectionSession.Status.COMPLETED
                          if summary["overall_verdict"] == "PASS"
                          else InspectionSession.Status.COMPLETED_WITH_ATTENTION)
        session.completed_at = timezone.now()
    elif finish_incomplete:
        session.status = InspectionSession.Status.COMPLETED_WITH_ATTENTION
        session.completed_at = timezone.now()
    else:
        session.status = InspectionSession.Status.IN_PROGRESS
        session.completed_at = None
    session.save(update_fields=["status", "completed_at"])
    return session_summary(session)
