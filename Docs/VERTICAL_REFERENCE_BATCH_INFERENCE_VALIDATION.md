# Vertical Golden Reference batch inference validation

## Execution flow

1. The Inspection Setup JavaScript prepares each named device through the group endpoints. Preparation validates and stores the source and crop with hashes. It makes no ABBY request.
2. Generate validates local ABBY configuration, checks the prepared evidence, freezes the group and queues each device in a transaction. Repeated Generate requests return the frozen group.
3. The existing reference executor claims each queued device. The process-wide admission gate and configured concurrency limit bound inference. The queue command can resume queued or expired claims without a browser.
4. Each crop passes through the existing hierarchical inspection engine and ABBY client. The engine preprocesses the image, constructs one primary request, parses the response and produces structured device and ferrule evidence. Existing adaptive verification and client retries can add requests when enabled.
5. The worker verifies the crop binding and structural evidence, rebuilds the deterministic annotation, and checks reference requirements. Eligible references are published to permanent storage. Required wiring approval or validation leaves the inferred draft available for review.
6. Submitted References → Open Vertical → Expand Reference Device shows the grouped device, OCR and ferrule evidence, images and structured metadata.

The trace runs through `reference_workflow.js`, `reference_group_views.py` and `services/reference_groups.py`. The worker calls `services/perception.py` and `services/admission.py`. The existing engine in `inspection_engine/v2_engine.py` and `engine.py` uses `abby_client.py` and `config.py`. Publication runs through `webapp/views.py`. The management command `process_reference_queue --watch` resumes queued and expired claims after a restart.

## Corrections

- Validate the local key, HTTPS endpoint, model and TLS configuration before freezing a group. No connectivity request is made during preflight.
- Preserve sanitized provider error codes and diagnostics, including authentication, network, timeout, rate limit, malformed or truncated response, image and evidence failures.
- Keep capacity-limited jobs scheduled after an admission timeout and handle retries arriving as a worker exits. Retry transient SQLite lock contention in queue operations and serialize publication within the process. A failed publication retains its inferred draft for review.
- Show pending validation and wiring approval separately from completed references.

## Transport-level results

The tests use synthetic images and the real Django endpoints, queue, inspection engine and ABBY client with a mocked HTTP transport. No real network request occurs. Test configuration limits concurrency to two and disables client retries.

| Scenario | Result |
| --- | --- |
| Three prepared images | Zero HTTP calls during preparation, three primary requests after Generate |
| Duplicate Generate | No additional requests |
| Five images, one rate-limited | Five primary requests, four references published before retry |
| Retry failed image | One additional request, five references published |
| Three images requiring wiring approval | Three requests, zero references before approval, three after approval |
| Capacity unavailable | Jobs requeue and complete after capacity is released |
| Expired claim | Queue command recovers the job without browser polling |

Maximum observed concurrent HTTP requests was two. Tests check source and crop identity, device and upper/lower ferrule OCR, provider metrics, deterministic annotation, permanent evidence integrity and signed publication. Separate tests cover sanitized errors, invalid configuration, invalid images and publication failure.

The offline suite passed 868 tests, with 4 skipped and 8 subtests passed. The focused run passed 28 tests with 3 live tests skipped. Two additional view regression checks passed after the final presentation adjustment. Django system checks passed.

## Live ABBY

The runtime found a local `.env`, an HTTPS endpoint, a configured model and TLS verification. The effective API key was absent. Live connectivity and extraction remain unverified. No live inference was run.

To opt in using the existing configuration, set both `PANELSIGHT_LIVE_TESTS=1` and `PANELSIGHT_LIVE_MULTI_IMAGE=1` and run `python -m pytest tests/integration/test_live_abby.py::test_live_hierarchical_multi_image_smoke -q`. This test uploads only its generated synthetic images.

## Files changed

- `webapp/services/reference_groups.py` — local preflight, diagnostics, queue recovery and publication handling.
- `webapp/views.py` — preserve database lock errors for group publication retries after cleanup.
- `webapp/reference_group_views.py` and `webapp/templates/webapp/_reference_devices.html` — present validation and approval states.
- `tests/test_reference_transport.py` — end-to-end transport, concurrency, failure, recovery and persistence coverage.
- `tests/test_vertical_reference_groups.py` — supply a synthetic key for offline configuration preflight.
- `tests/integration/test_live_abby.py` — opt-in synthetic multi-image smoke test.
- `Docs/VERTICAL_REFERENCE_BATCH_INFERENCE_VALIDATION.md` — this report.
