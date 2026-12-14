"""Regression snapshots: verdicts/issue codes for bundled synthetic samples and prompt stability."""
import pytest

from panelsight.inspection.pipeline import InspectionPipeline
from panelsight.prompts.templates import PROMPT_VERSION, RULES_HASH
from tests.conftest import REF_PATH, SAMPLES, make_settings

EXPECTED = {
    "panel_pass": ("PASS", set()),
    "panel_mismatch": ("FAIL", {"INCORRECT_POSITION", "INCORRECT_TERMINAL_ASSIGNMENT", "INCORRECT_SEQUENCE"}),
    "panel_glare": ("REVIEW", {"UNREADABLE_LABEL", "SEQUENCE_UNVERIFIED"}),
    "panel_missing_ferrule": ("REVIEW", {"CANDIDATE_COUNT_MISMATCH", "MISSING_FERRULE_EVIDENCE", "SEQUENCE_UNVERIFIED"}),
    "panel_wrong_device_id": ("FAIL", {"INCORRECT_DEVICE_ID"}),
}

# If STATIC_RULES change, PROMPT_VERSION must be bumped and this snapshot updated deliberately.
PROMPT_SNAPSHOT = ("ps-observe-2.0.0", RULES_HASH)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_sample_snapshots(tmp_path, name):
    s = make_settings(tmp_path)
    pl = InspectionPipeline(s)
    res = pl.run(pl.prepare([SAMPLES / f"{name}.png"], REF_PATH, "op", "P", "Q"), export=False)
    verdict, codes = EXPECTED[name]
    actual = {i.code.value for i in res.issues if i.severity.value in ("FAIL", "REVIEW", "ERROR")}
    assert res.verdict.value == verdict and actual == codes


def test_auto_roi_proposals_stable(tmp_path):
    from panelsight.imaging.preprocessing import load_image
    s = make_settings(tmp_path)
    rois = InspectionPipeline(s).auto_rois(load_image(SAMPLES / "panel_pass.png", "x"))
    assert sorted(r.roi_type.value for r in rois) == ["device", "device_id", "lower_terminal_row", "upper_terminal_row"]


def test_prompt_version_snapshot():
    assert (PROMPT_VERSION, RULES_HASH) == PROMPT_SNAPSHOT
