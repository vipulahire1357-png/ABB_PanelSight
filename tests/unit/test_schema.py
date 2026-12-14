import json

import pytest

from panelsight.verification.schema import (InvalidModelResponse, observation_json_schema, parse_detections,
                                            parse_observations)


def obs(mark, status="READABLE", label="-X-1", issue=None, **kw):
    d = {"mark": mark, "status": status, "detected_label": label, "terminal_label": None, "orientation": "UPRIGHT",
         "issue": issue}
    d.update(kw)
    return d


def J(*items, **top):
    return json.dumps({"observations": list(items), **top})


def test_valid_response_sorted():
    r = parse_observations(J(obs(2), obs(1, "UNREADABLE", None, "GLARE")), [1, 2])
    assert [o.mark for o in r.observations] == [1, 2] and r.observations[0].issue == "GLARE"


@pytest.mark.parametrize("text,msg", [
    (J(obs(1), extra=1), "schema"),
    (J({**obs(1), "confidence": 0.9}), "schema"),
    (J(obs(3)), "invalid mark"),
    (J(obs(1), obs(1)), "duplicate"),
    (J(obs(1)), "missing"),
    ('{"observations": [{"mark": 1, "status": "READ', "truncated"),
    ("", "empty"),
    ("Here you go: " + J(obs(1), obs(2)), "malformed"),
    (J(obs(1, label=None), obs(2)), "READABLE requires"),
    (J(obs(1, "UNREADABLE", "-X-?", "BLUR"), obs(2)), "no guessing"),
    (J(obs(1, "UNREADABLE", None, None), obs(2)), "requires an issue"),
    (J(obs("1"), obs(2)), "schema"),
    (J(obs(1, status="MAYBE"), obs(2)), "schema"),
    ("[1, 2]", "object"),
])
def test_rejections(text, msg):
    with pytest.raises(InvalidModelResponse, match=msg):
        parse_observations(text, [1, 2])


def test_single_fence_wrapper_tolerated():
    r = parse_observations("```json\n" + J(obs(1)) + "\n```", [1])
    assert r.observations[0].detected_label == "-X-1"


def test_json_schema_restricts_marks():
    s = observation_json_schema([1, 2, 3])
    items = s["properties"]["observations"]["items"]
    assert items["properties"]["mark"]["enum"] == [1, 2, 3] and items["additionalProperties"] is False
    assert s["properties"]["observations"]["minItems"] == 3


def test_legacy_detections():
    d = parse_detections('{"detections":[{"k":"ferrule","i":"-A-1","b":[1,2,3,4]}]}')
    assert d.detections[0].k == "ferrule"
    with pytest.raises(InvalidModelResponse):
        parse_detections('{"detections":[{"k":"cable","i":"","b":[1,2,3,4]}]}')
