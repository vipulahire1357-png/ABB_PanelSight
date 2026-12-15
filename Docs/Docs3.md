# ABB PanelSight — Phase 3: Image Preparation and Inspect

## 1. Role and primary objective

Act as a senior Python/Django architect, full-stack developer, computer vision engineer and industrial inspection application developer.

Implement Phase 3 of ABB PanelSight directly within my existing local project directory.

Completed phases:

- Phase 1 — Common Inspection Engine.
- Phase 2 — Inspection Setup.

Reference repository:

https://github.com/vipulahire1357-png/ABB_PanelSight.git

The objective of Phase 3 is to implement the complete **Image Preparation and Inspect** page, allowing associates to select a project, identify a panel, select a registered device class, capture or upload a device image, manually crop it, generate structured observations, review and correct OCR errors, and submit the inspection.

Reuse the existing inspection engine and Phase 2 components wherever possible.

The submitted inspections must become reliable, immutable input records for the Phase 4 Comparison Engine.

Directly implement all necessary changes in the existing local project.

Do not generate a downloadable ZIP, portable package or separate application.

---

## 2. Analyze the existing project

Before implementing anything, thoroughly analyze the current local project.

Specifically inspect:

### Common Inspection Engine

- `inspection_engine/engine.py`
- `inspection_engine/schemas.py`
- `inspection_engine/abby_client.py`
- `inspection_engine/annotation.py`
- `inspection_engine/validation.py`
- `inspection_engine/image_processing.py`
- `inspection_engine/coordinates.py`
- `inspection_engine/verification.py`
- `inspection_engine/config.py`

### Existing Django application

- `webapp/models.py`
- `webapp/views.py`
- `webapp/forms.py`
- `webapp/urls.py`
- `webapp/services/perception.py`
- `webapp/services/projects.py`
- `webapp/services/storage.py`
- `webapp/templates/webapp/base.html`
- `webapp/templates/webapp/inspection_setup.html`
- `webapp/static/webapp/js/workflow.js`
- `webapp/static/webapp/css/app.css`
- `webapp/management/commands/cleanup_drafts.py`
- Existing migrations.
- Django settings.
- Existing environment configuration.
- `tests/test_webapp.py`
- All existing Phase 1 tests.
- `README.md`
- `IMPLEMENTATION_REPORT.md`

Understand the actual existing data contracts, image coordinate conventions, generation draft lifecycle, correction mechanism, storage hierarchy and submission workflow.

The local project is the source of truth because it may contain changes newer than GitHub.

Check Git status and preserve existing uncommitted changes.

Run all existing offline tests before implementation and establish a regression baseline.

Do not unnecessarily redesign working Phase 1 and Phase 2 functionality.

---

## 3. Architectural principles

Maintain the following principles:

**AI for perception. Programming for deterministic processing. Humans for ambiguity resolution.**

There must be only one Common Inspection Engine.

Both application workflows must use it:

```text
Inspection Setup
        |
        |--- Shared image preparation
        |--- Shared perception service
        |--- Shared annotation engine
        |--- Shared observation rendering
        |--- Shared label correction logic
        |
        v
Golden Reference

Image Preparation and Inspect
        |
        |--- Shared image preparation
        |--- Shared perception service
        |--- Shared annotation engine
        |--- Shared observation rendering
        |--- Shared label correction logic
        |
        v
Submitted Inspection
```

Golden Reference creation and regular inspection have different business requirements but must not have separate AI perception pipelines.

Refactor existing shared functionality only where necessary to enable clean reuse.

Do not duplicate entire templates, JavaScript files, API clients or inspection logic.

---

## 4. Technology stack

Preserve the current technology stack:

- Python.
- Django.
- SQLite.
- Django ORM.
- Django templates.
- HTML.
- CSS.
- Vanilla JavaScript.
- HTML Canvas.
- Browser MediaDevices API.
- OpenCV.
- Pydantic.
- Existing ABBY API client.
- Existing automated testing infrastructure.

Do not introduce:

- Node.js.
- React.
- npm.
- Vite.
- Additional frontend frameworks.
- Additional AI providers.
- Direct Google Gemini API.
- Custom detection or OCR models.
- Unnecessary background-processing infrastructure.

Keep the application compatible with the existing Windows development environment.

---

## 5. Sidebar integration

Enable the second sidebar page:

**Image Preparation and Inspect**

Maintain the existing sidebar order:

1. Inspection Setup.
2. Image Preparation and Inspect.
3. Inspection Result and Review.
4. Inspection History.

Phase 1 and Phase 2 functionality must remain operational.

The third and fourth pages should remain disabled or clearly marked as upcoming until their respective phases are implemented.

Use the existing base layout, navigation styles, typography, colors, form styling and responsive behavior.

Do not redesign the entire application.

The new page should feel like a natural extension of the existing Inspection Setup page.

---

## 6. Image Preparation and Inspect page

The page must contain three logical sections:

1. Inspection Details.
2. Image Preparation.
3. Inspection Output.

The Inspection Output section appears after processing.

### Section A — Inspection Details

Provide the following fields in the specified order:

1. Select Project — dropdown.
2. Panel ID — text input.
3. Device Class — dropdown.
4. Associate Name — text input.

All four fields are required.

Suggested desktop arrangement:

```text
Select Project              Panel ID

Device Class                Associate Name
```

### Section B — Image Preparation

Provide:

- Upload Image.
- Take Photo.
- Image preview.
- Manual crosshair image cropping.
- Reset Crop.
- Confirm Crop.
- Inspect button.

### Section C — Inspection Output

Provide:

- Original cropped image.
- Annotated inspection image.
- Device information.
- Upper and lower ferrule information.
- Processing status.
- Relevant warnings.
- Edit button.
- Save Changes.
- Cancel.
- Submit Inspection button.

Reuse the existing Phase 2 visual components.

Do not introduce unnecessary dashboards, analytics or additional cards.

---

## 7. Project selection

Load the project dropdown from the existing `Project` model and project services.

Display only active, non-archived projects.

Do not create a separate project table or project selection mechanism.

When a project is selected:

- Load the available device classes belonging to that project.
- Clear any previously selected device class from another project.
- Prevent stale Golden Reference selection.
- Update relevant form validation.
- Invalidate or explicitly discard incompatible inspection drafts.

If the selected project has no submitted Golden References, display:

"No Golden References have been submitted for this project. Create a Golden Reference in Inspection Setup before inspecting devices."

Disable Inspect until a valid Golden Reference can be selected.

Reuse the existing Remove Project functionality where appropriate.

Removing a project must archive it rather than delete its historical data.

Archived projects must not receive new inspections.

---

## 8. Panel ID

Provide a required Panel ID text field.

Panel ID represents the physical electrical panel being inspected.

It is separate from:

- Project ID.
- Device Class.
- Device Name.
- Device ID extracted through OCR.
- Inspection record ID.

For example:

```text
Project: Project A
Panel ID: PNL-001
Device Class: VMR
Detected Device Name: Voltage Monitoring Relay
Detected Device ID: BAR1
```

Validate Panel ID server-side.

Reject blank or whitespace-only values and unreasonable input lengths.

Preserve meaningful characters, including hyphens, underscores and leading zeros.

Treat Panel ID as an identifier, not a numeric quantity.

Do not convert Panel ID into an integer.

Use a safe internal identifier for filenames rather than trusting Panel ID as a filesystem path.

The same Panel ID may contain multiple device classes.

The same Panel ID may appear in different projects.

Do not assume that Panel ID is globally unique across the application.

---

## 9. Device Class dropdown

This is a critical requirement.

The Device Class dropdown must contain only classes with successfully submitted Golden References belonging to the selected active project.

Do not allow associates to enter arbitrary device classes.

Use the existing `GoldenReference` model as the authoritative source.

The current repository stores `device_class` directly on `GoldenReference`.

Do not unnecessarily introduce a separate DeviceClass model or migrate the existing architecture solely for this feature.

Load the device classes dynamically whenever the selected project changes.

Suggested dropdown API response:

```json
{
  "references": [
    {
      "reference_id": "uuid",
      "device_class": "VMR"
    },
    {
      "reference_id": "uuid",
      "device_class": "Contactor"
    }
  ]
}
```

The displayed option should be the Device Class.

The internal selected value should identify the exact Golden Reference record.

Server-side validation must confirm:

- The Golden Reference exists.
- It belongs to the selected project.
- The project is active.
- The reference is eligible for inspection.
- Required reference files and metadata are available.

Never trust the selected dropdown value without server-side validation.

Do not expose the expected ferrule labels in this inspection form.

Independent extraction must not be biased by the expected Golden Reference values.

---

## 10. Associate Name

Provide a required Associate Name field.

The field identifies the person performing the inspection.

Validate and preserve the entered name.

Associate Name is manually entered attribution, not authenticated identity.

Do not introduce fake authentication or claim that a typed name proves identity.

Retain Associate Name after successful inspection submission to support repeated inspections.

Keep the data model compatible with future authenticated associate accounts.

---

## 11. Reuse image upload

Reuse the image upload functionality from Phase 2.

Support:

- JPG.
- JPEG.
- PNG.
- WEBP.

Required behavior:

- Select image.
- Preview image.
- Replace image.
- Clear image.
- Validate image type.
- Validate image size.
- Validate pixel dimensions.
- Reject corrupt images.
- Normalize image orientation.

Reuse the existing `decode_upload()` service and Common Inspection Engine image-processing functionality.

Do not send the image to ABBY when it is initially uploaded.

The AI request must occur only after the user explicitly clicks Inspect.

---

## 12. Reuse camera capture

Reuse the existing browser camera capture implementation.

Support:

- Open Camera.
- Live camera preview.
- Capture Photo.
- Retake Photo.
- Use Photo.
- Close Camera.
- Camera selection where supported.

Release camera streams after capture, cancellation, navigation and errors.

Handle camera permission failures gracefully.

Maintain image upload as a fallback.

Document browser camera requirements, including localhost or HTTPS.

Do not create a second independent camera implementation.

Extract shared camera functionality from the existing JavaScript where necessary.

Ensure the Inspection Setup camera workflow continues to work after refactoring.

---

## 13. Manual crosshair cropping

Reuse the existing manual image cropper.

Requirements:

- Crosshair cursor.
- Click-and-drag rectangular crop.
- Support dragging in every direction.
- Clear crop boundaries.
- Darkened unselected area.
- Reset Crop.
- Confirm Crop.
- Cropped image preview.
- Mouse and touch compatibility where supported.

Ensure coordinate mapping remains accurate when the browser scales the original image.

Use the existing server-side crop contract:

```json
{
  "x": 100,
  "y": 200,
  "width": 800,
  "height": 1200
}
```

These coordinates refer to the orientation-corrected source image pixels.

Reuse the existing `crop_png()` function where appropriate.

The server must:

- Validate integer coordinates.
- Check crop bounds.
- Enforce minimum dimensions.
- Crop using the original-resolution image.
- Produce the canonical cropped PNG.

Do not generate the canonical inspection crop from a low-resolution browser screenshot.

The exact canonical crop supplied to the engine must be preserved for future comparison and review.

---

## 14. Inspect button and perception workflow

When the associate clicks Inspect:

1. Validate project, Panel ID, selected Golden Reference and Associate Name.
2. Validate source image and confirmed crop.
3. Bind the inspection draft to the exact selected Golden Reference.
4. Create the canonical cropped image.
5. Run the existing Common Inspection Engine.
6. Receive structured observations.
7. Generate the OpenCV annotated image.
8. Store the original perception result in the server-side draft.
9. Display the generated observations.
10. Allow associate review and permitted OCR corrections.

Reuse the existing service:

```python
from webapp.services.perception import inspect_bytes

metadata, annotated_image = inspect_bytes(
    cropped_image_bytes,
    filename="inspection.png",
)
```

Adapt the integration to the actual current local implementation.

Do not instantiate a second API client or duplicate the ABBY payload.

Continue using:

- ABBY API.
- `gemini-3.8-flash`.
- Existing environment variables.
- Existing prompts.
- Existing structured output schemas.
- Existing coordinate conversion.
- Existing OpenCV annotation.

The regular inspection and Golden Reference creation workflows must call the same perception service.

---

## 15. Independent extraction policy

The AI perception request must extract what is physically visible in the inspected image.

Do not provide the expected Golden Reference labels as answers or hints during the initial extraction.

Do not instruct the model to make the inspected device match the Golden Reference.

Do not infer missing text using expected wiring conventions.

Do not silently replace detected OCR values with expected values.

For example:

```text
Golden Reference: -BAR1-L2

Actual inspected image: -BAR1-L3

Required extracted observation: -BAR1-L3
```

The objective of this phase is to preserve actual observations, including defects.

The Golden Reference is used to establish the inspection's reference relationship.

The deterministic comparison itself will be implemented in Phase 4.

---

## 16. Processing and loading behavior

While the inspection is running:

- Disable the Inspect button.
- Prevent duplicate requests.
- Show a processing indicator.
- Preserve form inputs.
- Preserve the selected image and crop.
- Prevent premature inspection submission.
- Keep the application responsive.

Reuse the existing Phase 2 loading mechanism.

Do not display fabricated processing percentages.

Handle ABBY errors, including:

- Missing API key.
- Invalid authentication.
- ABB network or VPN issues.
- Timeout.
- Rate limiting.
- Invalid response.
- Malformed JSON.
- Truncated response.
- Incomplete observations.

Display understandable error messages.

Never expose sensitive credentials or unrestricted gateway responses.

Allow explicit retry or reanalysis.

A browser refresh must not automatically trigger another ABBY request.

Use server-side generation keys, draft ownership and revision tracking to prevent duplicate or stale processing.

---

## 17. Inspection output

After processing, render the structured result using programming, not AI-generated HTML.

Reuse the existing Phase 2 result presentation.

### Images

Display:

- Original cropped image.
- OpenCV annotated image.

Allow the associate to inspect or enlarge both images.

Maintain the existing annotation colors and visual conventions.

Do not use red boxes to represent manufacturing defects at this stage because the comparison engine has not yet been implemented.

### Device information

Display:

| Device Name | Device ID | Device ID Coordinates |
|---|---|---|
| Extracted device name | Extracted OCR ID | Pixel coordinates |

Use the existing perception schema:

```python
perception.device.name
perception.device.box_px
perception.device_id.text
perception.device_id.box_px
```

Handle missing observations safely.

### Ferrule information

Display the following exact four-column table:

| Upper Ferrules ID | Upper Ferrules Coordinates | Lower Ferrules ID | Lower Ferrules Coordinates |
|---|---|---|---|

Requirements:

- Upper ferrules ordered from left to right.
- Lower ferrules independently ordered from left to right.
- Coordinates remain read-only.
- Preserve exact OCR text.
- Handle different upper/lower ferrule counts.
- Show empty cells where the opposite row contains fewer observations.
- Preserve existing observation identifiers.
- Show unassigned ferrules separately.
- Clearly distinguish unreadable labels from absent observations.
- Display image and structural warnings.

Do not imply that upper and lower entries occupying the same table row are electrically paired.

Use the existing `panelsight.perception.v1` schema.

Do not redesign its core structure unnecessarily.

---

## 18. Edit inspection observations

The output must be read-only by default.

Provide an explicit Edit button.

Allow editing only:

1. Device Name.
2. Device ID.
3. Upper Ferrule IDs.
4. Lower Ferrule IDs.

The following must remain read-only:

- Device bounding box.
- Device ID bounding box.
- Ferrule coordinates.
- Ferrule count.
- Observation identifiers.
- Ferrule ordering.
- Upper/lower assignments.
- Original image.
- Original AI extraction.

Do not allow the associate to add, remove or reposition ferrules through the label editor.

If detection or coordinates are incorrect, provide a Reanalyse or Retake Photo option.

### Manual correction rules

The associate must correct OCR to match the physical text visible in the image.

The associate must not edit observations merely to match expected Golden Reference values.

Store the original AI output separately from the corrected result.

For every correction, record:

- Observation ID.
- Field name.
- Original AI value.
- Previous reviewed value.
- New reviewed value.
- Associate Name.
- Timestamp.
- Draft revision.
- Manual correction source.

Preserve meaningful OCR punctuation, prefixes, suffixes, case and leading zeros.

Reject unknown observation IDs and unauthorized fields.

### Important existing implementation detail

The Phase 2 correction endpoint also supports observation statuses and row dispositions.

Do not blindly expose these as arbitrary editable fields in Phase 3.

Keep label editing strictly limited to the permitted fields.

If explicit uncertainty or visibility confirmation is needed, implement it as a separate, audited review control.

Do not let an associate erase structural or detection warnings simply by marking an observation as correct.

---

## 19. OpenCV overlay regeneration

When the associate saves corrected OCR values:

- Update the reviewed result server-side.
- Preserve the original AI result.
- Regenerate the OpenCV annotated image.
- Update the displayed table.
- Update the annotation preview.
- Persist correction provenance.

Reuse:

```python
from webapp.services.perception import regenerate_overlay

annotated_bytes = regenerate_overlay(
    crop_path,
    corrected_metadata,
)
```

Use the canonical cropped image.

Do not call ABBY for label correction, table rendering or overlay regeneration.

The overlay must always correspond to the latest saved reviewed metadata revision.

Prevent stale browser image caching by using revision-specific image identifiers or URLs.

---

## 20. Inspection draft architecture

The existing `GenerationDraft` model is designed around Golden Reference creation and contains administrator-specific fields.

Do not overload it with unrelated inspection fields without assessing the architectural consequences.

Preferred approach:

- Retain the existing `GenerationDraft` model for Golden References.
- Add an `InspectionDraft` model for associate inspections.
- Reuse shared processing, image preparation, correction and storage services.

Alternatively, generalize the draft architecture if it can be done cleanly and safely without breaking existing Golden Reference records.

Do not perform unnecessary destructive migrations.

An InspectionDraft should contain the equivalent of:

- UUID.
- Unique generation key.
- Session ownership.
- Project relationship.
- Panel ID.
- Golden Reference relationship.
- Device Class derived from the reference.
- Associate Name.
- Source image path.
- Canonical cropped image path.
- Crop coordinates.
- Original AI perception.
- Reviewed perception.
- Correction audit.
- Visibility review information.
- Processing state.
- Revision number.
- Created timestamp.
- Updated timestamp.

Use clear lifecycle states compatible with the current application.

For example:

```text
uploaded
processing
ready
error
submitted
discarded
```

Use server-side state as the source of truth.

Do not trust browser-submitted complete perception metadata.

Persist and validate the exact relationship between draft, project, Panel ID, Golden Reference and image.

---

## 21. Permanent Inspection data model

Create a permanent `Inspection` model using Django ORM.

Suggested fields:

- UUID primary key.
- Project relationship.
- Exact Golden Reference relationship.
- Panel ID.
- Associate Name.
- Inspection attempt number.
- Detected Device Name.
- Detected Device ID, nullable where unresolved.
- Source image path.
- Canonical cropped image path.
- Annotated image path.
- Metadata path.
- Original perception JSON.
- Reviewed perception JSON.
- Corrections.
- Crop coordinates.
- Processing status.
- Comparison status.
- Submitted timestamp.
- Source draft relationship or unique source draft identifier.

Avoid redundant project, class and reference fields that can become inconsistent.

Where useful, preserve immutable historical display values in metadata.

Use protective foreign-key behavior to prevent accidental removal of references used by inspections.

Ensure each submitted draft can create at most one permanent Inspection record.

Do not store an entire image as a Base64 string inside SQLite.

Store image files on disk and maintain validated file references in the database.

### Processing status

Reuse:

```text
COMPLETE
NEEDS_REVIEW
ERROR
```

### Comparison status

Use an explicit pending state, such as:

```text
PENDING_COMPARISON
```

Do not assign manufacturing PASS, FAIL or REVIEW outcomes during Phase 3.

Processing uncertainty and manufacturing comparison outcomes are separate concepts.

A COMPLETE extraction is not evidence that the device is electrically correct.

---

## 22. Golden Reference binding

This is essential for future comparison consistency.

Every inspection must be linked to the exact submitted Golden Reference selected when inspection generation begins.

Store:

- Golden Reference record ID.
- Device Class.
- Reference version, using the existing metadata version.
- Reference metadata digest or equivalent immutable identity.
- Relevant reference image digest.
- Project identity.

The existing Golden Reference metadata contains:

```text
panelsight.golden_reference.v1
```

Preserve compatibility with that contract.

Do not retrieve the most recent Golden Reference dynamically during future comparison without considering the reference originally used.

A future change to the Golden Reference must not silently change the historical interpretation of an existing inspection.

Where the current application has only version 1, preserve that version information rather than building an unnecessary replacement/version-management workflow now.

Reject submission if the selected reference has become invalid, unavailable or inconsistent with the draft.

---

## 23. Multiple panels and repeated inspections

The application must support:

- Multiple panels within one project.
- Multiple device classes within one panel.
- The same device class across different panels.
- Multiple inspection attempts for the same panel and class.
- Reinspection after physical corrections.

Example:

```text
Project A
    PNL-001
        VMR — Attempt 1
        VMR — Attempt 2
        Contactor — Attempt 1

    PNL-002
        VMR — Attempt 1
        Contactor — Attempt 1
```

Do not overwrite earlier inspections.

Do not create a uniqueness constraint that permanently prevents reinspection of the same panel and device class.

A repeated click submitting the same draft is a duplicate request and must be prevented.

A deliberately initiated new inspection is a valid new inspection attempt.

Distinguish these cases clearly.

Use collision-safe attempt identifiers and database-backed uniqueness where appropriate.

Assume one target device instance per registered Device Class within a panel for the current MVP. If a panel contains several identical device classes with different physical positions or expected IDs, document this limitation and preserve an extension point for future device-instance identification.

---

## 24. Submit Inspection

Provide an explicit Submit Inspection button.

Before submission, require the associate to confirm that the extracted or corrected observations represent what is visible in the inspected image.

### Submission prerequisites

Validate:

- Active project.
- Valid Panel ID.
- Valid Golden Reference relationship.
- Associate Name.
- Valid server-side draft.
- Matching draft revision.
- Valid source and canonical cropped image.
- Valid structured perception data.
- Explicit associate confirmation.
- Consistency of the original and reviewed metadata.

### Critical difference from Golden Reference submission

A Golden Reference must satisfy stricter completeness requirements because it defines the expected correct configuration.

An actual inspection must be capable of preserving incomplete, defective and ambiguous observations.

Do not reuse Golden Reference submission validation unchanged.

The following must not automatically block submission of a legitimate inspection:

- Wrong Device ID.
- Wrong ferrule ID.
- Different ferrule count.
- Extra ferrules.
- Potentially missing ferrules.
- Unreadable labels.
- Occluded ferrules.
- Partial row visibility.
- Ambiguous observations.

Preserve these conditions so the Phase 4 Comparison Engine can classify them correctly.

Do not force the associate to fabricate missing labels or resolve every warning to submit an inspection.

A structurally valid `NEEDS_REVIEW` perception result should be eligible for submission as uncertain evidence.

However, a completely failed API request or unusable ERROR result must not be silently submitted as a successfully processed inspection.

Require reanalysis for total processing failure.

Record diagnostic failures separately where appropriate.

### Successful submission

After submission:

1. Create the permanent Inspection record.
2. Preserve the exact Golden Reference relationship.
3. Save source and canonical cropped images.
4. Save the latest annotated image.
5. Save original and reviewed metadata.
6. Save correction audit and warnings.
7. Save processing metrics.
8. Set comparison status to pending.
9. Display a clear submission confirmation.
10. Prepare the form for the next device.

Do not perform the actual Golden Reference comparison.

---

## 25. Inspection storage hierarchy

Extend the permanent storage created during Phase 2.

The current storage service uses safe project and reference folder components with UUID suffixes.

Reuse the actual existing class folder associated with the selected Golden Reference.

Do not create parallel or duplicate class folders.

Do not use a new inspection UUID as the class-folder identifier.

Use the existing `reference_path()` logic or resolve the validated parent directory from the selected Golden Reference's stored paths.

The logical structure should be:

```text
Inspection History/
    <Project Name>__<Project Folder UUID>/
        <Device Class>__<Reference UUID>/
            Images/
                0000_golden_reference.png
                0000_golden_reference_annotated.jpg

                0001_PNL-001_<inspection_id>.png
                0001_PNL-001_<inspection_id>_annotated.jpg

                0002_PNL-002_<inspection_id>.png
                0002_PNL-002_<inspection_id>_annotated.jpg

            Metadata/
                0000_golden_reference.json

                0001_PNL-001_<inspection_id>.json
                0002_PNL-002_<inspection_id>.json
```

Preserve the actual Phase 2 folder structure and existing source-image files.

The Golden Reference must remain the first identifiable reference record, numbered `0000`.

Inspection images and corresponding metadata must have matching base filenames.

Annotated images use an `_annotated` suffix.

Source images may use a `_source` suffix with the correct original extension.

Use database-backed sequence allocation or another collision-safe naming mechanism.

Do not depend on `len(files) + 1` for unique sequence generation.

Ensure safe handling of concurrent submissions.

Never overwrite a Golden Reference or previous inspection.

---

## 26. Inspection metadata schema

Create an application-level metadata schema:

```text
panelsight.inspection.v1
```

Embed the existing `panelsight.perception.v1` structures unchanged wherever possible.

Suggested metadata structure:

```json
{
  "metadata_schema_version": "panelsight.inspection.v1",
  "inspection_id": "uuid",
  "project": {
    "id": "project-uuid",
    "name": "Project A"
  },
  "panel_id": "PNL-001",
  "device_class": {
    "name": "VMR"
  },
  "golden_reference": {
    "id": "reference-uuid",
    "version": 1,
    "metadata_sha256": "hash"
  },
  "associate_name": "Associate A",
  "attempt": 1,
  "submitted_at": "ISO-8601 timestamp",
  "processing_status": "COMPLETE",
  "comparison_status": "PENDING_COMPARISON",
  "filenames": {
    "source": "source.jpg",
    "image": "inspection.png",
    "annotated": "inspection_annotated.jpg",
    "metadata": "inspection.json"
  },
  "image_hashes": {
    "source_sha256": "hash",
    "canonical_sha256": "hash",
    "annotated_sha256": "hash"
  },
  "crop_box": {
    "x": 100,
    "y": 200,
    "width": 800,
    "height": 1200
  },
  "original_perception": {},
  "perception": {},
  "corrections": [],
  "review_information": {},
  "processing_warnings": [],
  "coordinate_conventions": {},
  "provider": {},
  "metrics": {}
}
```

The above is a proposed application metadata contract.

Adapt it to the actual existing schema conventions.

The `original_perception` must preserve the original AI extraction before manual corrections.

The `perception` field must contain the latest reviewed observations.

Preserve:

- Device and ferrule coordinates.
- Raw and canonical coordinates.
- Observation identifiers.
- Row visibility.
- Ambiguous observations.
- Extraction provenance.
- Manual correction provenance.
- API and processing warnings.

The future comparison engine must be able to consume Golden Reference and inspection metadata without reverse-engineering frontend HTML.

---

## 27. Database and file consistency

Reuse existing safe storage utilities.

Ensure permanent records are only published after the required files are successfully stored.

Use:

- Safe path resolution.
- Atomic file writes.
- Collision-safe filenames.
- Short database transactions.
- Staged publication.
- Compensating cleanup.
- Recovery handling.
- Unique submission constraints.

Do not hold a SQLite write transaction open while waiting for ABBY.

Database transactions do not automatically roll back filesystem changes.

A failed submission must not:

- Leave an active Inspection record referencing missing files.
- Overwrite existing references.
- Delete previous inspections.
- Corrupt a shared class folder.
- Produce duplicate inspection records.

Cleanup must remove only files belonging to the failed or abandoned operation.

Extend the existing `cleanup_drafts` management command to safely handle abandoned inspection drafts.

Never delete submitted inspection evidence during temporary draft cleanup.

---

## 28. Post-submission form behavior

After a successful inspection submission, prepare the page for rapid repeated device inspections.

Retain:

- Selected Project.
- Panel ID.
- Associate Name.

Clear:

- Device Class selection.
- Selected image.
- Manual crop.
- Generated observations.
- Unsaved corrections.
- Previous draft identifiers.

This allows an associate to inspect several different devices within the same panel without repeatedly entering common information.

Provide a simple way to change Panel ID when moving to the next panel.

Do not reuse previous inspection images, metadata or draft revisions for the next inspection.

Show a concise success message containing the submitted Panel ID, Device Class and inspection identifier.

Do not display a manufacturing PASS or FAIL result.

---

## 29. Shared component refactoring

The current Phase 2 frontend uses:

```text
webapp/templates/webapp/inspection_setup.html
webapp/static/webapp/js/workflow.js
webapp/static/webapp/css/app.css
```

Analyze the actual implementation.

Where necessary, extract shared reusable components for:

- Project selection.
- Camera capture.
- Image upload.
- Image cropper.
- Image preview.
- Processing indicator.
- Perception result rendering.
- Device information.
- Ferrule tables.
- Label editor.
- Correction audit handling.
- Annotation refresh.
- Error rendering.

Suggested template structure:

```text
webapp/templates/webapp/
    base.html
    inspection_setup.html
    image_preparation_inspect.html

    components/
        image_preparation.html
        camera_modal.html
        image_cropper.html
        perception_result.html
        observation_table.html
```

Suggested services:

```text
webapp/services/
    perception.py
    projects.py
    storage.py
    drafts.py
    corrections.py
    inspections.py
```

These are proposed boundaries, not mandatory file names.

Do not introduce excessive abstraction.

Do not duplicate existing functionality merely to match the suggested structure.

Keep Golden Reference-specific and inspection-specific submission rules separate.

---

## 30. Suggested application routes

Add routes appropriate to the existing application conventions.

For example:

```text
GET  /inspect/

GET  /projects/<project_id>/references/

POST /inspections/generate/

POST /inspection-drafts/<draft_id>/correct/

POST /inspection-drafts/<draft_id>/submit/

POST /inspection-drafts/<draft_id>/discard/

GET  /inspection-drafts/<draft_id>/image/<kind>/
```

Adapt naming and routing to the existing project.

Ensure:

- Correct HTTP methods.
- CSRF enforcement.
- Session-bound draft access.
- Server-side input validation.
- Controlled image-serving routes.
- Appropriate HTTP status codes.
- Consistent JSON response formats.

Do not expose arbitrary filesystem paths to the browser.

Do not make the Inspection History directory publicly accessible.

---

## 31. State management and edge cases

Explicitly handle:

- Changing the selected project.
- Changing Panel ID after generation.
- Changing the selected Device Class.
- Changing Associate Name.
- Uploading a replacement image.
- Retaking a photo.
- Changing crop coordinates.
- Refreshing the page.
- Navigating to another page.
- Opening multiple browser tabs.
- Double-clicking Inspect.
- Double-clicking Submit.
- Concurrent edits.
- Stale AJAX responses.
- Network interruption.
- Archiving the selected project.
- Missing Golden Reference files.
- Failed image storage.

Changing the source image or crop must invalidate previous observations.

Changing project, Panel ID or selected reference must invalidate the existing draft or require a clearly validated rebinding operation.

For simplicity, prefer invalidating incompatible drafts and requiring a fresh inspection rather than silently rebinding historical results.

Use revision checks to prevent stale edits and submissions.

Require unsaved label changes to be saved or discarded before submission.

Never attach extracted observations to the wrong image, panel or reference.

---

## 32. Security and reliability

Preserve all existing Phase 1 and Phase 2 security safeguards.

Implement:

- CSRF protection.
- Server-side form validation.
- Session-bound draft ownership.
- Restricted editable fields.
- Safe template rendering.
- ORM-based database access.
- Image size restrictions.
- Path traversal protection.
- Safe storage naming.
- Secret redaction.
- Duplicate request prevention.
- Bounded API concurrency.
- Controlled image access.
- Immutable submitted evidence.

Do not expose ABBY credentials to the browser.

Do not upload images to any AI provider other than the configured ABBY gateway.

Do not overwrite the existing `.env`.

Use the existing trusted local application configuration.

Clearly document that production authentication and authorization remain necessary before network-wide deployment.

---

## 33. Latency and token optimization

Reuse the existing Common Inspection Engine without unnecessarily increasing AI usage.

The normal inspection workflow should require one primary ABBY extraction request, excluding required retries.

Reuse existing optional targeted verification where appropriate.

Do not automatically enable expensive verification for every inspection.

Do not invoke ABBY for:

- Project selection.
- Loading device classes.
- Panel ID validation.
- Associate Name validation.
- Camera preview.
- Manual cropping.
- Label correction.
- OpenCV annotation regeneration.
- Inspection submission.
- Reading existing metadata.

Do not include the Golden Reference JSON or expected labels in every initial extraction request.

Preserve existing prompt versions and gateway configuration.

Use actual measured latency and token metrics from the existing engine.

Do not invent caching support, token savings or performance benchmarks.

---

## 34. Prepare for Phase 4 Comparison Engine

Phase 3 must establish a clean data interface for Phase 4.

Every submitted inspection should provide:

```text
Golden Reference reviewed perception
                  +
Inspection reviewed perception
                  +
Original canonical images
                  +
Device and ferrule coordinates
                  +
Row visibility and uncertainty
                  +
Reference identity and version
```

Expose these through a simple reusable application service or clearly documented model interface.

The future comparison engine should be able to load the exact Golden Reference and inspection observations using an inspection ID.

It must not need to call ABBY again merely to retrieve existing observations.

Do not implement the actual comparison algorithm yet.

Do not:

- Compare arrays by index.
- Match ferrule labels against expected labels.
- Detect manufacturing wrong/missing/extra ferrules.
- Implement spatial matching or homography.
- Generate manufacturing PASS/FAIL/REVIEW decisions.
- Implement defect-colored review overlays.

These belong exclusively to Phase 4 and Phase 5.

---

## 35. Testing requirements

Run all existing Phase 1 and Phase 2 tests before and after implementation.

Add meaningful Phase 3 automated tests.

### Project and Golden Reference selection

Test:

- Active projects appear.
- Archived projects are excluded.
- Device classes belong to the selected project.
- Classes without submitted references are unavailable.
- A reference from another project is rejected.
- Missing reference files are handled correctly.
- Projects without Golden References display a useful empty state.

### Inspection details

Test:

- Required Panel ID.
- Required Associate Name.
- Panel ID leading zeros.
- Panel ID containing permitted punctuation.
- Same Panel ID across different projects.
- Multiple classes within one panel.

### Image preparation

Test:

- Valid image upload.
- Unsupported and corrupt images.
- Image size restrictions.
- Crop coordinate validation.
- Canonical image orientation.
- Portrait and landscape crops.
- Image replacement invalidating previous observations.

### Engine integration

Test:

- Existing perception service is invoked.
- A normal inspection uses one primary mocked extraction request.
- Expected Golden Reference labels are not injected into the extraction prompt.
- COMPLETE results.
- NEEDS_REVIEW results.
- ERROR results.
- Network or API failures.
- Duplicate requests.
- Stale extraction responses.

### Manual corrections

Test:

- Device Name editing.
- Device ID editing.
- Upper/lower ferrule ID editing.
- Rejection of coordinate changes.
- Rejection of observation deletion.
- Rejection of unknown observation IDs.
- Preservation of original AI observations.
- Audit recording.
- Revision conflict handling.
- Annotation regeneration without API calls.

### Submission

Test:

- Successful submission.
- Duplicate submission prevention.
- Exact Golden Reference binding.
- Wrong detected labels preserved.
- Different ferrule counts preserved.
- Unreadable labels preserved.
- Ambiguous observations preserved.
- Partial visibility preserved.
- Legitimate NEEDS_REVIEW submission.
- Total processing failure cannot become a successful inspection.
- Submission to archived projects is blocked.
- Multiple inspection attempts.
- Concurrent filename allocation.
- Database failure.
- File write failure.
- Reference files remain unchanged.
- Correct post-submission form state.

### Storage

Test:

- Existing reference class folder is reused.
- Images and metadata share matching base filenames.
- Golden Reference `0000` remains unchanged.
- Previous inspections are not overwritten.
- Safe filename handling.
- Temporary draft cleanup.
- Permanent file preservation.

### Security

Test:

- CSRF.
- Session ownership.
- Unauthorized draft access.
- Path traversal.
- Tampered metadata.
- Invalid reference selection.
- Secret redaction.
- Safe display of OCR text.

### Regression

Ensure:

- Phase 1 CLI still works.
- Phase 1 engine tests still pass.
- Golden Reference creation still works.
- Phase 2 correction and submission still work.
- Project creation and archiving remain consistent.
- Existing stored references remain accessible.

Use mocked ABBY responses for offline tests.

Do not make automated tests depend on live ABBY access.

Do not claim that mocked tests establish real-world AI accuracy.

---

## 36. Complete associate SOP

The completed Phase 3 workflow must be:

```text
Open ABB PanelSight
        |
Image Preparation and Inspect
        |
Select Project
        |
Enter Panel ID
        |
Select Device Class
        |
Enter Associate Name
        |
Upload Image or Take Photo
        |
Manual Crosshair Crop
        |
Confirm Crop
        |
Click Inspect
        |
Existing Common Inspection Engine
        |
ABBY API + gemini-3.8-flash
        |
Structured Observations
        |
OpenCV Visual Overlay
        |
Display Read-only Device and Ferrule Data
        |
Associate Reviews Physical Observations
        |
Correct OCR Labels if Required
        |
Regenerate OpenCV Overlay Locally
        |
Confirm Reviewed Observations
        |
Submit Inspection
        |
Save Database + Images + Metadata
        |
Bind Inspection to Exact Golden Reference
        |
Set PENDING_COMPARISON
        |
Clear Device-specific Fields
        |
Inspect Next Device
```

---

## 37. Implementation order

Execute the work in the following sequence:

1. Analyze the local project.
2. Establish Phase 1 and Phase 2 test baseline.
3. Analyze reusable Phase 2 frontend and backend components.
4. Define the InspectionDraft and Inspection data models.
5. Create safe database migrations.
6. Implement reference selection and validation.
7. Enable the second sidebar page.
8. Implement Inspection Details form.
9. Integrate the existing image upload and camera components.
10. Integrate the existing manual cropper.
11. Integrate the existing perception service.
12. Implement server-side inspection draft processing.
13. Reuse structured observation rendering.
14. Implement restricted label correction and auditing.
15. Implement local overlay regeneration.
16. Implement permanent inspection storage.
17. Implement idempotent inspection submission.
18. Implement post-submission form behavior.
19. Establish the Phase 4 data interface.
20. Extend temporary draft cleanup.
21. Test all direct and indirect workflows.
22. Execute all regression tests.
23. Resolve implementation-related issues.
24. Update documentation.

Do not stop after writing an implementation plan.

Implement the actual working functionality in the existing project.

---

## 38. Scope restrictions

Implement only Phase 3 and necessary direct or indirect integration changes.

Do not implement:

- Phase 4 Comparison Engine.
- Phase 5 Inspection Result and Review.
- Phase 6 complete Inspection History interface.
- Phase 7 comprehensive optimization and production validation.
- Manufacturing PASS/FAIL algorithms.
- Defect detection reports.
- Missing or extra ferrule matching.
- Golden Reference spatial alignment.
- Managerial analytics.
- Unrelated UI redesign.

Do not unnecessarily rebuild the completed Common Inspection Engine.

---

## 39. Definition of done

Phase 3 is complete when:

- The second sidebar page is functional.
- Active projects can be selected.
- Panel ID can be entered.
- Device Class dropdown displays only submitted Golden References for the selected project.
- Associate Name can be entered.
- Images can be uploaded or captured.
- Manual crosshair cropping works.
- The existing Common Inspection Engine performs extraction.
- ABBY remains the sole AI provider.
- Device and ferrule observations are displayed.
- OpenCV annotation is displayed.
- Upper and lower ferrules are independently ordered from left to right.
- Only permitted labels are editable.
- Manual corrections are audited.
- Coordinates cannot be modified by the associate.
- Original AI observations remain preserved.
- Valid ambiguous inspections can be submitted without fabricated labels.
- Submitted inspections are linked to the exact Golden Reference.
- Images and metadata are saved in the existing reference class folder.
- Golden Reference files remain unchanged.
- Multiple panels and device classes are supported.
- Reinspection does not overwrite historical evidence.
- Duplicate submissions are prevented.
- Comparison status remains pending.
- Phase 1 and Phase 2 continue working.
- Automated regression tests and Phase 3 tests pass.
- The application provides reliable input records for Phase 4.

Live ABBY and physical camera validation must be reported separately from automated tests.

---

## 40. Final delivery

After implementation, provide a concise report containing:

1. Summary of completed functionality.
2. Existing components reused.
3. New files created.
4. Existing files modified.
5. Database models and migrations.
6. Shared component architecture.
7. Inspection draft lifecycle.
8. Golden Reference binding mechanism.
9. Permanent inspection folder structure.
10. Inspection metadata schema.
11. Security and reliability improvements.
12. Actual Phase 1 regression test results.
13. Actual Phase 2 regression test results.
14. Actual Phase 3 test results.
15. Known limitations.
16. Manual testing requirements.
17. Readiness assessment for Phase 4.

Run applicable checks using the existing virtual environment, such as:

```powershell
.\.venv\Scripts\python.exe manage.py check

.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run

.\.venv\Scripts\python.exe manage.py migrate

.\.venv\Scripts\python.exe -m pytest -q
```

Adapt commands to the actual local environment.

Provide the correct application startup command.

Do not overwrite my existing `.env`.

Do not reset or delete the database.

Do not delete existing Golden References.

Do not delete existing images, metadata or Phase 1 output.

Do not create a new Git branch.

Do not push changes to GitHub.

Do not create a pull request.

Do not generate a downloadable ZIP or portable package.

Directly develop and integrate everything in my existing local ABB_PanelSight project directory.

**Primary objective: Build a complete, accurate, reliable and efficient associate inspection workflow that reuses the existing Common Inspection Engine and Inspection Setup components, preserves actual physical observations and produces immutable inspection records ready for the Phase 4 Comparison Engine.**