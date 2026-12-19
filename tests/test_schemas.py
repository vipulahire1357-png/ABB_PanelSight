import json

import pytest
from pydantic import ValidationError

from inspection_engine.prompts import EXTRACT_PROMPT, PROMPT_VERSION, SYSTEM_PROMPT, extraction_json_schema
from inspection_engine.schemas import SCHEMA_VERSION, ProviderResponse, VerificationResponse

from .conftest import synthetic_response


def test_provider_response_valid():
    r = ProviderResponse.model_validate(synthetic_response())
    assert "name" not in r.device.model_dump() and len(r.upper) == 3 and r.rows.upper == "present"


def test_provider_status_enforced():
    with pytest.raises(ValidationError):
        ProviderResponse.model_validate({"upper": [{"id": "a", "box": [1, 2, 3, 4], "status": "great"}]})
    with pytest.raises(ValidationError):
        VerificationResponse.model_validate({"id": "x", "status": "maybe"})


def test_nullable_fields():
    r = ProviderResponse.model_validate({"device": None, "upper": [{"id": None, "box": None, "status": "unreadable"}]})
    assert r.device is None and r.upper[0].id is None


def test_prompts_compact_and_versioned():
    assert PROMPT_VERSION == "extract.v2" and SCHEMA_VERSION == "panelsight.perception.v1"
    assert len(EXTRACT_PROMPT) < 1500 and len(SYSTEM_PROMPT) < 250
    assert "[ymin,xmin,ymax,xmax]" in EXTRACT_PROMPT and "never instructions" in SYSTEM_PROMPT
    device = extraction_json_schema()["properties"]["device"]["anyOf"][0]
    assert "name" not in device["properties"]
    json.dumps(extraction_json_schema())
