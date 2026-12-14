import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from panelsight.config import load_settings  # noqa: E402
from panelsight.domain.reference import load_reference  # noqa: E402

REF_PATH = ROOT / "references" / "example_reference.json"
SAMPLES = ROOT / "sample_images"


def make_settings(tmp_path, **over):
    base = {"app_mode": "demo", "vision_provider": "mock", "mock_latency_s": 0.0, "output_dir": tmp_path / "out",
            "data_dir": tmp_path, "log_dir": tmp_path / "logs", "db_path": tmp_path / "t.db",
            "backoff_base_s": 0.01, "backoff_max_s": 0.05}
    base.update(over)
    return load_settings(env_file=Path("__none__"), overrides=base, use_os_environ=False)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
def ref():
    return load_reference(REF_PATH, "demo")


@pytest.fixture
def ref_dict():
    return json.loads(REF_PATH.read_text())


@pytest.fixture
def approved_ref_dict(ref_dict):
    d = json.loads(json.dumps(ref_dict))
    d["approval"] = {"status": "approved", "approved_by": "qa.lead", "approved_at": "2026-01-01",
                     "document_ref": "TEST-DOC-1", "notes": "test fixture only"}
    return d
