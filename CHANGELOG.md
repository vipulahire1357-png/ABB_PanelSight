# Changelog

## 1.0.0 - 2026-12-14
Complete rebuild of the PanelSight prototype into a reference-based inspection system.

Added
- Golden Reference schema (`panelsight.reference.v1`) and deterministic comparison engine.
- PASS / FAIL / REVIEW / ERROR decision engine with issue codes, evidence and fail-closed PASS gate.
- Provider abstraction: Abby (reconstructed `abby_file` format, unverified), native Gemini (`google-genai`), mock.
- Tight ROI cropping, Set-of-Mark overlays, prompt/context caching, strict structured outputs,
  bounded asynchronous verification with retries, Retry-After, deadlines and cancellation.
- Five-tab Tkinter application, SQLite history with migrations, append-only human review.
- Evidence folder, `panelsight.inspection.v1` results, ZIP export, benchmark, health check, smoke test.
- Windows `setup.bat`, `run.bat`, `demo.bat`, `test.bat`; documentation and operator SOP.

Changed
- Malformed model detections are no longer silently skipped; the crop fails closed.
- `panelsight.image.v1` extraction kept via `main.py --extract` and `extraction_v1/` in each inspection.
- `pandas` dependency removed; OpenCV added.
