# Production readiness blockers and transparent validation statement

PanelSight now includes a Django image-generated reference draft and staff review workflow over the existing Python engine. Main blockers:

1. Merge actual generated ZIP engine with web orchestration; preserve existing crop-level concurrency, caching, strict native Gemini schemas and Set-of-Mark overlays.
2. Verify actual Abby gateway request schema, model ID and response fields with authorized test data.
3. The existing Gemini adapter uses `google-genai`'s supported but legacy `generateContent` interface. Current Google documentation recommends the Interactions API for new integrations; migrate only after validating SDK version, image input, structured-output schema, thinking settings, caching and stateless data-retention behavior.
4. Add per-job cancellation and detailed stage progress. A persistent SQLite-backed worker now runs generation/inspection outside web requests, polls for jobs, and requeues stale work after restart; worker recovery still needs runtime validation.
5. Add project-level ownership and least-privilege roles beyond the current authenticated/staff distinction.
6. Independent engineering approval is still needed; staff who create a draft can approve it, and a free-text drawing reference is not a controlled signature.
7. Verify terminal assignment and completeness using a calibrated visual workflow; high confidence alone is not sufficient proof. The first-pass AI may hallucinate terminal associations.
8. Build labeled real-world validation data; measure false PASS, mismatch recall, OCR accuracy, and review rate. No metrics should be asserted without measurement.
9. Port inspection execution to hardened WSGI + HTTPS, media access policy, malware/file inspection, retention and failure recovery.
10. Run fresh Windows 10/11 installation and GUI acceptance tests. This workspace's `.venv` points to a Python 3.11 executable that is no longer available, so Django runtime tests and migration checks could not be executed here.

## Implementation status

Implemented: image upload and blind extraction through the shared ROI/crop/Set-of-Mark pipeline; draft observation review; staff-only correction and approval; reference revisions; ABB-first transient failover configuration; DB migration and upload safety checks; existing inspection history and evidence features remain in place.

Not verified: Django runtime, migration application, Windows launch, live Abby/Gemini, and production quality KPIs. ROI drawing, image rotation/editing, per-crop mixed-provider provenance, disagreement UI and per-job cancellation remain unimplemented. This is **not a production-accepted release**.
