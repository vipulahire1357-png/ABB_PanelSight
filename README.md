# ABB PanelSight 1.0.0

AI-assisted visual inspection of electrical panels and switchgear assemblies against an approved
**Golden Reference**. PanelSight verifies the right device, device ID, ferrule, ferrule ID, terminal
assignment, physical position and (where visually verifiable) orientation, and produces a traceable
PASS / FAIL / REVIEW / ERROR verdict with evidence.

> Visual inspection supports, but never replaces, required electrical testing, plant quality
> procedures or safety procedures.

## Features

- Tkinter desktop app: setup, image preparation (zoom/pan, multi-ROI drawing/editing, Set-of-Mark
  preview, quality warnings), execution (progress, cancel), results (verdict, annotated images,
  expected vs detected, issue codes, evidence, append-only human review) and searchable history.
- Five Gemini harness optimizations, provider-aware:
  1. Tight ROI cropping with exact crop-to-original coordinate transforms.
  2. Set-of-Mark overlays (`[1]`, `[2]`, ...) with deterministic ordering and non-occluding labels.
  3. Prompt/context caching: stable versioned prefix (rules + reference structure), SHA-256 cache keys,
     TTL and invalidation; Gemini explicit caching when supported, implicit otherwise; never padded.
  4. Strict structured outputs: server-side JSON schema where supported, strict local Pydantic
     validation always; model-specific minimal thinking configuration.
  5. Asynchronous concurrent crop verification: bounded queue, semaphore (default 3), timeouts,
     deadline, backoff with jitter, Retry-After, cancellation, deterministic ordering.
- Deterministic Golden Reference engine: the model only *observes* (blind transcription); Python decides.
- Providers: **Abby** (ABB gateway, reconstructed `abby_file` payload), **native Gemini**
  (official `google-genai` SDK) and a deterministic **mock** (simulated, offline). No silent fallback.
- SQLite history with migrations, immutable automated results, append-only reviews.
- Evidence folder + ZIP export; legacy `panelsight.image.v1` extraction output preserved.

## System requirements

Windows 10/11, Python 3.11 (64-bit), ~1 GB disk. No GPU, no Docker, no model weights.
Abby requires ABB network/VPN and an Abby API key. Native Gemini requires a Google API key and
documented authorization for external image processing.

## Quick start (Windows)

1. Extract the ZIP to a folder (paths with spaces are fine).
2. Double-click `setup.bat` (creates `.venv`, installs dependencies, creates `data/` and `output/`,
   initialises the database, copies `.env.example` to `.env` only if `.env` does not exist, runs a health check).
3. Double-click `demo.bat` - offline demonstration, no API key needed. Results are labelled SIMULATED.
4. Configure a real provider in `.env` (see below), then double-click `run.bat`.
5. `test.bat` runs the automated tests and the offline smoke test.

### Equivalent manual commands

```bat
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python.exe main.py --init-db
.venv\Scripts\python.exe main.py --health
.venv\Scripts\python.exe main.py --demo --test-images        & rem demo GUI
.venv\Scripts\python.exe main.py                             & rem GUI with .env settings
.venv\Scripts\python.exe main.py --demo --headless --images sample_images\panel_mismatch.png --zip
.venv\Scripts\python.exe main.py --extract --images photo1.jpg   & rem legacy panelsight.image.v1
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe scripts\smoke_test.py
.venv\Scripts\python.exe scripts\benchmark.py
```

Headless exit codes: 0 PASS, 10 FAIL, 11 REVIEW, 12 ERROR, 2 configuration error, 3 inspection error.

## API configuration

Abby (ABB internal):
```env
APP_MODE=development
VISION_PROVIDER=abby
ABBY_API_KEY=<your key>
ABBY_MODEL=<exact model ID from https://api.abby.abb.com/documentation/>
```
`ABBY_IMAGE_FORMAT=abby_file` reconstructs the prototype's payload format; it is unverified - confirm with the Abby documentation (`openai_url` is the alternative). If the gateway
rejects `response_format`, PanelSight continues without it; local strict validation is unchanged.

Native Gemini (external):
```env
VISION_PROVIDER=gemini
GEMINI_API_KEY=<key>
GEMINI_MODEL=<model ID verified in Google documentation>
GEMINI_THINKING_LEVEL=<lowest level supported by that model, or empty>
ALLOW_EXTERNAL_IMAGE_PROCESSING=true      # only with documented authorization
```

## Modes

| Mode | Provider | References | Release authorization |
| --- | --- | --- | --- |
| demo | mock allowed | demo references allowed | never |
| development | abby / gemini / mock | unapproved -> REVIEW | never |
| production | abby / gemini only, TLS required | approved only | only PASS with approved reference and real provider |

## Architecture overview

See `docs/ARCHITECTURE.md`. Packages: `config`, `domain`, `imaging`, `detection`, `prompts`,
`providers`, `caching`, `verification`, `inspection`, `storage`, `reporting`, `ui`, `utils`.

## Testing

`test.bat`, or `python -m pytest` (152 tests incl. a GUI test that needs a display) and
`python scripts/smoke_test.py` (8 offline end-to-end scenarios). No credentials or network needed.

## Troubleshooting

See `docs/TROUBLESHOOTING.md`. Logs: `data/logs/panelsight.log` (JSON lines, secrets redacted).

## Important limitations

Automatic ROI/candidate proposals are OpenCV heuristics tuned on the bundled synthetic images; on real
panels the operator must verify or draw ROIs. Live Abby/Gemini behaviour, Windows execution and accuracy
on real ABB images have not been verified in this build - see `docs/BUILD_REPORT.md`.
