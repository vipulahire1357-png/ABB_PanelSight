# Web inspection workflow

The browser application and CLI share `panelsight.inspection.pipeline.InspectionPipeline` through the `InspectionEngine` façade.

## Golden Reference draft

1. Choose a project and device class; upload one JPEG, PNG or WEBP source image.
2. Draw and confirm the original-pixel ROI. The request validates the crop and persists the source, metadata and job key without calling a provider.
3. The worker invokes `InspectionEngine.extract()` without a Golden Reference. Extraction emits `panelsight.observation.v1` plus crop and annotation artifacts.
4. Staff reviews each candidate, corrects labels, excludes false detections, verifies the device ID and explicitly confirms only visible terminal relationships.
5. Approval validates the new Golden Reference, snapshots the revision and its raw/corrected observation artifacts, then activates the new revision.

## Inspection session

1. Create a session with project, panel/work order and the required approved references.
2. For each device, upload or capture an image, draw a confirmed ROI and submit the inspection. The request stores the source, ROI, crop, selected reference snapshot, session link and idempotency key.
3. The worker invokes `InspectionEngine.inspect()`. This runs the same reference-independent extraction before reference comparison.
4. Session progress is based on the latest result for each required reference. Aggregate PASS requires every required device to have a final PASS; any fail, review, error or pending device prevents it.
5. Use the session report, browser evidence explorer or complete session ZIP to review/share retained evidence.

All object boxes use EXIF-oriented source-image pixel coordinates. Unknown coverage and unverified associations remain explicit; the system does not infer physical connectivity from visual proximity.
