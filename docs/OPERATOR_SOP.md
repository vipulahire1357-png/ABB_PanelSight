# ABB PanelSight operator procedure

## Prepare a Golden Reference

1. Sign in with an authorized staff account and open **Inspection Setup**.
2. Select or create the project. Enter the device class and optional title. Leave the device ID blank when it is not yet confirmed from the visible nameplate.
3. Upload one clear JPEG, PNG or WEBP image. Draw a crop that includes the identity marking and all terminal/ferrule evidence required for the reference, then submit the confirmed crop.
4. Wait for the persistent worker job to reach **Needs Review**. In simulation mode, treat observations as synthetic and do not use them for plant decisions.
5. Review every candidate. Correct the visible text and terminal marking. Exclude false detections. Confirm a ferrule-to-terminal link only when the physical path is clearly visible. Enter and verify the actual device ID.
6. Save a draft while review is incomplete. Approve only after comparison with the approved drawing and physical evidence. Approval creates a new revision and retains prior revisions and the uncorrected observations.

## Run a multi-device inspection

1. Open **Image Preparation & Inspect** and start a session. Choose the project, every approved device reference required for the panel, and the panel/work-order identifiers.
2. Upload or capture an image for one required device. The browser may offer the rear camera on supported mobile devices; file upload remains available.
3. Draw the smallest crop that keeps the device ID, required terminals and ferrules visible. Confirm the crop to enable submission.
4. Submit the inspection. The request is stored as `PENDING`; the local worker performs extraction and comparison asynchronously.
5. Open **Inspect next device** from the active session and repeat for each required reference. Check session progress to see completed, pending and attention results.
6. Open each result to review original, crop and annotated evidence, findings and provider details. Add a human disposition when authorized; this records a review event and does not rewrite the automated result.
7. Finish the session after all devices are inspected. Closing with pending devices marks the session **Completed With Attention**. A closed session cannot accept further inspections.
8. In History or the session page, browse the evidence tree, download the JSON report, or export a complete ZIP. The ZIP contains the session report and one project-organized evidence directory per device inspection.

## Read the status correctly

- **PASS** means all configured required visual checks produced verified matches. It is not an electrical safety certification or release authorization.
- **FAIL** means a verified mismatch was found.
- **REVIEW** means an observation, association, coverage claim or required check is uncertain or incomplete.
- **ERROR** means the worker could not complete the inspection. Check the error and provider configuration, then correct the issue before retrying.
- **Session PASS** requires a final PASS for every required device reference. A fail, review, error or unfinished requirement prevents a session pass.

## Evidence and support

The project archive is stored under `data/projects/<project-code>-<project-id>/`. Approved reference revisions are under `golden_references/`; extraction drafts are under `reference_drafts/`; inspections are under `inspection_sessions/<session-id>/devices/<inspection-id>/`. Keep database, uploaded media and project archives together in backups. Never remove or modify the original evidence to correct an observation; create a reviewed revision instead.

For provider errors, confirm the configured provider, model and credentials with the system administrator. Live image uploads require the application's authorization settings. Mock-mode results are simulated and are suitable only for local demonstration and tests.
