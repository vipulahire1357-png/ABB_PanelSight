# Build report - ABB PanelSight 1.0.0

Build date: 2026-12-14. Build environment: Linux container, Python 3.12.7 (Python 3.11 is the target;
3.11 was not available in the build sandbox), OpenCV 4.11, Pillow 11.3, Pydantic 2.12, HTTPX 0.29, pytest 9.1.

## 1. Repository access status
`https://github.com/vipulahire1357-png/ABB-Inspection-System` and its raw files (`main.py`, `.env.example`,
`requirements.txt`, `find_abby_endpoint.py`, `ABB_README.md`) were requested. **No content was returned**;
the repository could not be inspected. The application was rebuilt independently from the specification
in the task. Nothing was committed or pushed.

## 2. Source files inspected
None from the repository (not accessible). Existing behaviour was taken from the task description.

## 3. Existing features preserved (reconstructed, NOT verified against original code)
| Original feature (as described) | Implementation |
| --- | --- |
| Tkinter multi-image selection, manual ROI cropping | `ui/app.py`, `ui/widgets.py` (multi-ROI, zoom/pan) |
| Pillow preprocessing | `imaging/preprocessing.py` (plus OpenCV) |
| Abby API, async HTTPX, configurable endpoint/model, retries, concurrency | `providers/abby.py`, `verification/runner.py` |
| Device / device ID / ferrule detection + OCR | observation prompts + OpenCV candidates + optional first-pass vision proposals |
| Normalized bbox -> original coordinates | `imaging/coordinates.py` (`norm1000_to_px`, `CropTransform`) |
| Annotated images, `panelsight.image.v1` JSON, metrics CSV, batch summary, ZIP | `reporting/exporter.py`, `inspection/extraction.py` (`main.py --extract`) |
Unverifiable: the exact original prompt text, the `abby_file` payload's acceptance by the gateway, the
original default model ID, the CLI flags of the original `main.py` and the content of `test images/`.

## 4. Features implemented
Golden Reference schema and engine; PASS/FAIL/REVIEW/ERROR decisions with issue codes and evidence;
three providers; five optimization techniques; five-tab desktop prototype; SQLite history with migrations and
immutability triggers; append-only human review; evidence folder and ZIP export; health check, smoke test
and benchmark; Python/Django management commands; documentation and SOP.

## 5. How the five techniques are integrated
| Technique | Where | Provider safeguards |
| --- | --- | --- |
| 1 Tight ROI cropping | `imaging/roi.py`, `pipeline.build_crops` | same for all providers; PNG by default; downscale only above `MAX_LONG_SIDE` |
| 2 Set-of-Mark | `imaging/set_of_mark.py` | marks tied to candidate IDs; labels placed outside boxes; coordinate mode available |
| 3 Prompt/context caching | `prompts/templates.py`, `caching/prompt_cache.py`, `GeminiProvider.prepare_cache` | Gemini explicit cache only if enabled and above minimum (never padded); Abby: stable prefix only, no unsupported parameters |
| 4 Structured output + minimal thinking | `verification/schema.py`, provider configs | Gemini `response_json_schema` + configurable thinking; Abby `json_object` (schema only if configured); strict local validation always |
| 5 Async concurrency | `verification/runner.py` | permits only during calls; transient-only retries; Retry-After; deadline; cancel |

## 6. Architectural decisions
See `ARCHITECTURE.md`. In short: the model observes and Python decides; expected labels are never sent to the
model; terminal identity is only verified from legible terminal markings; every check fails closed;
providers are explicit with no fallback; automated results are immutable.

## 7. Commands executed (build sandbox)
```
python scripts/generate_samples.py
python -m pytest -q                                  (without display: GUI test skipped)
xvfb-run -a python -m pytest -q                      (with virtual display: GUI test executed)
python scripts/smoke_test.py
python main.py --init-db
python main.py --health
python main.py --demo --headless --images sample_images/panel_mismatch.png --zip     (exit 10 = FAIL, expected)
python main.py --demo --extract --images sample_images/panel_pass.png
python main.py --headless --images sample_images/panel_pass.png                      (exit 0 = PASS, simulated)
python scripts/benchmark.py --repeats 2 --mock-latency 0.05
```

## 8. Actual test results
- Development tree: **152 passed** (with Xvfb), **151 passed + 1 skipped** without a display.
- Smoke test: 8/8 scenarios matched the expected verdict, inspection ZIP integrity OK:

| Scenario | Expected | Actual |
| --- | --- | --- |
| Successful matching inspection | PASS | PASS (simulated, not a release authorization) |
| Confirmed mismatch (swapped ferrules) | FAIL | FAIL |
| Unreadable label (glare) | REVIEW | REVIEW |
| Missing required evidence (no lower-row ROI) | REVIEW | REVIEW |
| Invalid model response | ERROR | ERROR |
| API failure (HTTP 503 after retries) | ERROR | ERROR |
| Missing ferrule detection | REVIEW | REVIEW |
| Wrong device ID | FAIL | FAIL |

- Results of the clean-extraction package check are in section 13.

## 9. Benchmark results (SIMULATED provider - plumbing only)
Mock provider with 0.05 s simulated latency, 5 synthetic images x 2 repeats. These numbers show the
pipeline works and that concurrency reduces wall time. They are **not** model latency, accuracy or cost.

| Variant | API requests | p50 inspection (s) | p95 (s) | Label accuracy* | False PASS* | REVIEW rate |
| --- | --- | --- | --- | --- | --- | --- |
| A full image baseline | 10 | 0.235 | 0.252 | 1.0 | 0.0 | 0.4 |
| B tight crop | 40 | 0.287 | 0.298 | 1.0 | 0.0 | 0.4 |
| C tight + SoM | 40 | 0.295 | 0.297 | 1.0 | 0.0 | 0.4 |
| D tight + structured | 40 | 0.287 | 0.299 | 1.0 | 0.0 | 0.4 |
| E full optimized (concurrency 3) | 40 | 0.196 | 0.206 | 1.0 | 0.0 | 0.4 |

*The mock returns the synthetic ground truth, so accuracy of 1.0 is by construction and says nothing
about model quality. Not measured: real API latency, input/output/cached/thinking tokens, cost (no verified
pricing supplied), accuracy on real images. Use `scripts/benchmark.py --live` with approved data.

## 10. Known limitations
- Automatic ROI and candidate proposal uses OpenCV heuristics (bright rectangular labels) tuned on the
  synthetic images. On real panels expect misses and false candidates; manual ROIs are the reliable path.
- Orientation comes only from the model-reported field; no independent geometric estimate.
- Device type is verified only if the reference defines a printed `type_marking`.
- The mock provider cannot read real photographs (it reports UNREADABLE without a ground-truth sidecar).
- YOLO / PaddleOCR adapters are not shipped (documented as future extensions; no weights available).
- Abby explicit caching is not implemented because no gateway caching API is known.

## 11. Untested functionality
- Live Abby gateway (endpoint, auth, model IDs, `abby_file` payload, JSON mode, usage fields).
- Live native Gemini (tested only against a fake SDK; `google-genai` could not be installed in the sandbox
  because there was no package index access).
- Windows execution of the Django management commands and browser UI on Windows
  (GUI tested only on Linux/Xvfb).
- Python 3.11 specifically (tested on 3.12.7; the code does not use 3.12-only features).
- Accuracy on real ABB panel images.

## 12. Required user configuration and production blockers
User configuration: `.env` provider settings (`ABBY_API_KEY`, `ABBY_MODEL`, or Gemini settings plus
authorization), `APP_MODE=production`, `AUTHORIZED_REVIEWERS`, approved Golden References in `references/`.

Remaining production blockers:
1. Windows acceptance testing of the Django setup, worker, test commands and browser UI.
2. Live Abby verification (payload format, model, JSON mode) with non-confidential images.
3. Approved ABB Golden References (the bundled one is demonstration data).
4. Accuracy validation on approved ground-truthed plant images (false PASS must be 0).
5. IT security / data-protection approval (and external processing approval if Gemini is used).
6. Quality approval of the SOP and the authorized reviewer list.

## 13. Package validation (clean extraction)
Archive `ABB_PanelSight_Production_v1.0.0.zip` was built, then extracted into a fresh temporary
directory whose path contains a space, and validated there (Linux sandbox):

| Step | Result |
| --- | --- |
| Archive integrity (`testzip`) | OK, 104 entries |
| Required files present | all present |
| Excluded content (.venv, __pycache__, .pyc, .env, .git, .db, logs) | none found |
| Empty placeholder modules | none |
| Development paths / secrets scan | none found |
| Imports (app, providers, extraction, benchmark) | OK |
| pytest with virtual display | 152 passed |
| pytest without display | 151 passed, 1 skipped (GUI) |
| Offline smoke test (8 scenarios + ZIP) | PASSED |
| `main.py --health` | HEALTHY (google-genai reported as not installed - optional) |
| Sample report (`--demo --headless panel_glare.png --zip`) | REVIEW, simulated, release_authorized=false, issues UNREADABLE_LABEL + SEQUENCE_UNVERIFIED; all report folders present; exit code 11 |
| Python/Django setup documented in README | yes |

Not executed: Windows management commands, `pip install -r requirements.txt`
(no package index access in the sandbox; dependencies were pre-installed except `google-genai`).
