"""Reliability policy: OCR vs. localization vs. occlusion vs. structural uncertainty."""
from inspection_engine.schemas import Observation

from comparison_engine.config import ComparisonConfig
from comparison_engine.corrections import ObservationAudit
from comparison_engine.uncertainty import assess_observation

CFG = ComparisonConfig()


def obs(**kw):
    base = dict(obs_id="U01", kind="ferrule", row="upper", text="-A1", status="ok", box_px=[10, 10, 30, 40], box_valid=True)
    base.update(kw)
    return Observation.model_validate(base)


def test_reliable_observation():
    r = assess_observation(obs(), ObservationAudit(), 100, 100, CFG)
    assert (r.presence, r.localization, r.ocr) == ("reliable", "reliable", "reliable")


def test_unreadable_text_is_presence_reliable_but_ocr_unavailable():
    r = assess_observation(obs(text=None, status="unreadable"), ObservationAudit(), 100, 100, CFG)
    assert r.presence == "reliable" and r.ocr == "unavailable"


def test_46_human_correction_resolves_ocr_even_if_status_retained():
    r = assess_observation(obs(text="-A1", status="unreadable", issues=["observation_unreadable"]),
                           ObservationAudit(text_corrected=True), 100, 100, CFG)
    assert r.ocr == "reliable" and r.human_corrected


def test_43_human_correction_never_resolves_structural_problems():
    for kwargs in (dict(status="occluded"), dict(issues=["duplicate_detection"]), dict(issues=["row_assignment_suspect"]),
                   dict(box_px=None, box_valid=False)):
        r = assess_observation(obs(**kwargs), ObservationAudit(text_corrected=True), 100, 100, CFG)
        assert r.localization != "reliable" or r.presence != "reliable" or r.occluded


def test_unaudited_change_is_uncertain():
    r = assess_observation(obs(), ObservationAudit(problems=["unaudited_text_change"]), 100, 100, CFG)
    assert r.ocr == "uncertain" and r.unaudited_change


def test_verification_conflict_is_ambiguous():
    o = obs(status="ambiguous", provenance={"verification": {"outcome": "conflict"}})
    assert assess_observation(o, ObservationAudit(), 100, 100, CFG).ocr == "uncertain"


def test_box_outside_image_is_not_localized():
    r = assess_observation(obs(box_px=[90, 90, 120, 120]), ObservationAudit(), 100, 100, CFG)
    assert r.box_problem == "box_outside_image" and r.localization == "unavailable"
