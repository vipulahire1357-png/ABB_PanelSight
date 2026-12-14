# Production readiness and validation status

The workspace now contains a unified reference-free observation engine, reviewed Golden Reference workflow, confirmed ROI upload, multi-device inspection sessions and project-scoped evidence exports. Those code paths still require runtime validation before operational acceptance.

## Validation still required

1. Restore the Python 3.11 installation referenced by `.venv\pyvenv.cfg`, then run Django system checks, migration checks and the test suite. This workspace could not run them because the configured base executable is missing.
2. Apply migration `0005_sessions_and_observation_artifacts` to a backed-up development database and verify existing users, references, inspections, media and evidence remain intact.
3. Verify the Abby gateway request/response schema, approved model ID, image format, structured output and timeouts using authorized test data. Validate Gemini separately only if its use is approved.
4. Exercise the worker's process supervision, interruption recovery, concurrent submissions, idempotency and archive handling on the supported Windows setup.
5. Add project-level ownership and least-privilege roles beyond the current authenticated/staff checks. Draft creators can currently approve their own reference draft if they have staff access.
6. Establish controlled drawing approval and independent engineering sign-off. A text drawing reference and staff identity are audit metadata, not a qualified electronic signature.
7. Build labeled, representative field data and measure false-pass rate, mismatch recall, OCR accuracy and review rate. Do not claim performance without those measurements.
8. Complete production deployment review for HTTPS, reverse proxy/static/media protection, malware scanning, retention, backups, worker supervision and incident handling.

## Current functional boundaries

- A user confirms one image crop per reference draft and one image crop per device inspection. Multi-image disagreement resolution and on-screen image rotation controls are not implemented.
- Terminal labels remain unverified unless a staff reviewer explicitly confirms the visible connection. The system does not infer a physical wire connection from proximity.
- Session aggregate PASS means all configured visual checks passed; it is not an electrical safety certification or release authorization.
- Mock mode is simulated and must not be used for actual inspection decisions.
- Django checks, migrations and tests have not been executed in this environment because `.venv` points to a Python 3.11 executable that is absent.

This code is not a production-accepted release until site-specific validation and review are complete.
