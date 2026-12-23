# Inspection Setup stabilization report

## Scope

Work was performed on the local `Optimization` branch at `47a58b126661a9b5b6ee5e49f42184ca071490c5`. The existing database and evidence were left intact. No Git commits, branch changes or remote operations were performed.

## Findings and changes

| Finding | Resolution |
| --- | --- |
| Reference detail called `is_technical` without importing it. Legacy device rows also assumed an InspectionDraft relationship on a GenerationDraft. | Import the existing issue policy and support both draft shapes. The existing warning filter remains in effect. |
| Reference processing combined inference and annotation, obscured failure stages and could require another inference after an annotation failure. | Save validated inference first, generate the canonical annotation afterward, and reuse saved evidence on retry. Expose the stage, category and recovery advice. Log the device ID, stage, category and exception type without raw exception content. |
| Configuration could depend on the process working directory. The current local configuration has no ABBY API key. | Resolve the project `.env` consistently for reference processing and web inference. Validate configuration before freezing the group and provide an actionable configuration error. No credentials were changed. |
| Interrupted claims or publication could leave work in an intermediate state. | Recover expired or missing claims, retain successful inference and preserve published devices. A failed capture can be replaced while retaining its previous files and recording their hashes. |
| A duplicate project and vertical legitimately returns HTTP 409. The response did not offer an appropriate recovery action. | Preserve uniqueness and offer Open or Resume when the requesting administrator has access. Other administrators cannot take over unfinished groups. |
| Multiple page surfaces could poll the same group and replace expanded reviews. | Share requests by status URL, avoid overlap, stop polling terminal groups, retry after transient network errors and preserve open reviews. |
| Django generated a fresh fallback secret on each process start. | Persist a private development key once. Windows uses user-scoped DPAPI and POSIX uses a private file. An explicitly configured secret takes precedence. Production still requires a strong configured secret. Existing invalidated sessions may require one sign-in. |
| Browsers requested a missing favicon. | Use the existing ABB SVG in both shared and sign-in heads and redirect `/favicon.ico` to it. |

The precise historical causes of the reported `ConfigError`, `ValueError` and `ReferenceFailure` cannot be established from the supplied messages alone. The missing key is a confirmed problem in the current runtime. Transport, parsing, validation, annotation and publication failures were exercised with controlled responses and failures.

## Existing reference records

The local SQLite database was inspected read-only. Group `56c19d13-94ee-48cf-9b20-fbde51939ab1` and all four supplied draft IDs were absent. The database contained two unrelated preparing groups. No repair, backup, inference or evidence changes were performed on these records. The four original images and their historical errors could not be verified here.

## ABBY configuration

The effective endpoint is `https://api.abby.abb.com/api/v1/chat/completions`, using `Authorization` with the `Bearer` scheme and model `gemini-3.8-flash`. Concurrency is 3, output limit 4096 tokens, request timeout 120 seconds and total deadline 300 seconds. TLS verification is enabled and no corporate CA bundle is configured. `ABBY_API_KEY` is unset in the effective configuration, so preflight rejects generation. No live ABBY request was authorized or made. Network access, credentials, corporate TLS trust and live response behavior remain unverified.

## Verification

- Local HTTP integration used a temporary database and evidence directories. It signed in, enforced CSRF, created a project and group, prepared four distinct non-uniform images, generated references, opened device details, approved wiring, published all four and signed out.
- The real inspection engine and ABBY client ran against a mocked HTTP transport. Tests verified zero requests during preparation, one primary request per eligible crop, correct image association, bounded concurrency, repeat-click and polling idempotency, partial failure and retry of only the failed device.
- Reference tests cover populated issue lists, multiple and partial devices, unreadable labels, upper and lower ferrules, unassigned observations, published and unpublished evidence, annotation retry, invalid image replacement and claim recovery.
- A separate-process session test verified that an authenticated session remains usable after process restart. Authentication tests cover role restrictions, sign-out, unauthorized requests and CSRF. Project tests cover duplicate validation, listing and archival.
- JavaScript tests verified shared polling, preservation of open reviews, stopping at completion and recovery after a transient network failure. Django system checks and migration checks passed. The reloaded development server returned HTTP 200 for the sign-in page and favicon.
- Browser accessibility capture failed, so visual inspection, actual camera capture and pointer-based crop-handle interaction could not be verified. Crop coordinate processing was tested automatically. The local HTTP test does not verify browser rendering or a live camera.

The final full suite reported **879 passed, 4 skipped and 8 subtests passed**. The focused setup and transport run reported **39 passed**, and the JavaScript polling tests reported **2 passed**. The requested vertical reference, web application and authentication test files reported 7, 7 and 17 passed respectively. Ruff's undefined-name and syntax checks and JavaScript syntax checks passed. All migrations were applied and no model changes were detected.

One earlier focused HTTP run failed during annotation. The subsequent focused run, ten standalone HTTP runs and the final full suite passed. The original exception type was not captured in the earlier failure, so its cause remains unconfirmed. The updated server log now records the exception type for future diagnosis without including its contents.

## Files changed

- `.gitignore`, `panelsight/settings.py`, `panelsight/dev_secret.py` — private persistent development secret.
- `panelsight/urls.py`, `webapp/templates/webapp/base.html`, `webapp/templates/webapp/login.html` — ABB favicon.
- `webapp/services/panel_output.py` — issue filtering import and legacy draft compatibility.
- `webapp/services/perception.py`, `webapp/services/reference_groups.py`, `webapp/views.py` — consistent configuration, staged processing and recovery. The shared publication change applies project configuration to grouped references.
- `webapp/reference_group_views.py`, `webapp/static/webapp/js/reference_workflow.js`, `webapp/templates/webapp/inspection_setup.html`, `webapp/templates/webapp/_reference_devices.html`, `webapp/templates/webapp/_reference_device_detail.html` — conflict actions, status refresh, diagnostics, replacement and crop access.
- `tests/test_reference_transport.py`, `tests/test_setup_stabilization.py`, `tests/test_setup_http.py`, `tests/js/reference_workflow.test.cjs` — transport, session, HTTP, regression and polling coverage.

The Inspection, Inspection Results and Inspection History workflows were left unchanged. Live provider validation and recovery of the missing original group remain open.
