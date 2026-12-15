# ABB PanelSight — Phase 2: Inspection Setup

## 1. Role and primary objective

Act as a senior Python/Django software architect, full-stack developer, computer vision engineer and industrial application designer.

Implement Phase 2 of ABB PanelSight directly within my existing local project directory.

Phase 1 — Common Inspection Engine — has already been implemented.

Reference repository:

https://github.com/vipulahire1357-png/ABB_PanelSight.git

The objective of Phase 2 is to establish the web application foundation and implement the complete **Inspection Setup** page, including project management, camera capture, manual image cropping, Golden Reference generation, manual OCR correction, submission and persistent storage.

Reuse the existing Phase 1 inspection engine.

Do not rebuild the AI perception pipeline.

Do not create a separate application, downloadable ZIP, portable package or external project directory.

Directly implement, integrate and test everything inside the current local ABB_PanelSight project.

---

## 2. Analyze the existing project before implementation

First thoroughly inspect the actual local project, including:

- Current Git status and local modifications.
- `inspection_engine/engine.py`
- `inspection_engine/__init__.py`
- `inspection_engine/schemas.py`
- `inspection_engine/abby_client.py`
- `inspection_engine/annotation.py`
- `inspection_engine/image_processing.py`
- `inspection_engine/validation.py`
- `inspection_engine/coordinates.py`
- `inspection_engine/sorting.py`
- `inspection_engine/verification.py`
- `inspection_engine/exporter.py`
- `inspection_engine/config.py`
- `inspection_engine/prompts.py`
- `tests/`
- `IMPLEMENTATION_REPORT.md`
- `README.md`
- `pyproject.toml`
- Dependency configuration.
- Existing environment configuration without exposing secrets.

Understand the actual interfaces, schemas, validation logic, coordinate conventions and export behavior.

The local project is the source of truth because it may contain changes newer than the GitHub repository.

Run existing offline Phase 1 tests before implementation to establish a baseline.

Preserve all working Phase 1 functionality.

Do not overwrite unrelated local changes.

---

## 3. Technology stack

Use:

- Python.
- Django.
- Django ORM.
- SQLite.
- Django templates.
- HTML5.
- CSS.
- Vanilla JavaScript.
- HTML Canvas for manual cropping.
- Browser MediaDevices API for camera capture.
- Existing OpenCV annotation engine.
- Existing ABBY API client.
- Existing Pydantic schemas.
- Existing Pytest infrastructure.

Use a supported Django release compatible with the project's Python environment.

Do not introduce:

- Node.js.
- npm.
- React.
- Vue.
- Angular.
- Vite.
- Separate frontend servers.
- Redis.
- Celery.
- Docker requirements for local execution.
- Google Gemini API keys.
- Additional AI providers.
- New computer vision models.

Keep the application lightweight, maintainable and suitable for eventual internal industrial deployment.

---

## 4. Application architecture

Extend the existing project rather than replacing it.

Suggested structure:

```text
ABB_PanelSight/
│
├── inspection_engine/          # Existing Phase 1 engine
│
├── panelsight/                 # Django project configuration
│   ├── settings.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
│
├── webapp/
│   ├── models.py
│   ├── views.py
│   ├── urls.py
│   ├── forms.py
│   ├── admin.py
│   ├── migrations/
│   │
│   ├── services/
│   │   ├── projects.py
│   │   ├── perception.py
│   │   ├── golden_reference.py
│   │   └── storage.py
│   │
│   ├── templates/webapp/
│   │   ├── base.html
│   │   ├── inspection_setup.html
│   │   └── components/
│   │       ├── sidebar.html
│   │       ├── image_cropper.html
│   │       ├── perception_result.html
│   │       └── project_selector.html
│   │
│   └── static/webapp/
│       ├── css/
│       └── js/
│
├── Inspection History/
├── data/
├── output/
├── tests/
├── test_images/
├── manage.py
├── .env.example
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
└── README.md
```

Adjust the proposed structure where necessary, based on the actual existing repository.

Maintain clear separation between:

- AI perception.
- Application business logic.
- Database operations.
- File storage.
- Frontend presentation.

Django views must not directly construct ABBY API requests.

All perception requests must go through the existing common inspection engine.

---

## 5. Application layout and sidebar

Create a professional, clean industrial web application named **ABB PanelSight**.

Use a consistent ABB-inspired visual language:

- White and light-gray backgrounds.
- Red primary action buttons.
- Dark readable typography.
- Subtle borders.
- Minimal shadows.
- Compact forms.
- Professional data tables.
- Consistent spacing.
- Clear status indicators.
- Responsive desktop and laptop layouts.

Avoid unnecessary gradients, animations, decorative cards and excessive whitespace.

### Sidebar order

1. Inspection Setup
2. Image Preparation and Inspect
3. Inspection Result and Review
4. Inspection History

Only Inspection Setup must be fully functional during Phase 2.

Show the remaining pages in the sidebar as clearly disabled or upcoming modules without broken navigation.

Do not implement their actual workflows yet.

The default application landing page must be Inspection Setup.

Create reusable base templates and components so later pages can share the same application layout.

---

## 6. Inspection Setup page

The page must contain four logical sections:

1. Create Project.
2. Create Golden Reference.
3. Generated Golden Reference output.
4. Submitted Golden References.

The generated output section should appear only after successful image processing or when partial observations are available for review.

Use a simple and efficient workflow suitable for an industrial administrator.

---

## 7. Create Project

Provide the following fields:

- Project Name — required.
- Description — optional.
- Create Project button.

### Functionality

When Create Project is clicked:

- Validate the project name.
- Reject blank or whitespace-only names.
- Prevent duplicate project names, including case-insensitive duplicates.
- Create the project record in SQLite.
- Generate a stable internal project identifier.
- Generate a safe, unique storage folder identifier.
- Update the active project dropdown.
- Automatically select the newly created project.
- Show a clear success message.
- Clear the project creation form.

Prevent duplicate submissions caused by double-clicking, page refreshes or concurrent requests.

The project must remain available after application restart.

### Project records

Allow the user to view existing active projects.

Provide a Remove Project button associated with the selected project.

Removal must require confirmation.

Removing a project must:

- Archive the project instead of permanently deleting it.
- Remove it from operational project dropdowns.
- Prevent new Golden References and future inspections from being added to it.
- Preserve all submitted Golden References.
- Preserve all stored images and metadata.
- Preserve its availability for the future Inspection History page.

Create reusable project selection services for active and historical projects.

Do not implement the full Inspection History page yet.

---

## 8. Create Golden Reference form

Provide the following fields:

- Select Project — dropdown of active projects.
- Device Class — editable text field.
- Admin Name — required.
- Description — optional.
- Upload Image button.
- Take Photo button.
- Image preview.
- Manual Crop interface.
- Generate Golden Reference button.

Device Class is entered by the administrator and represents the reference configuration being created.

Device Name is extracted by the AI and is a separate field.

Do not automatically assume the entered Device Class and extracted Device Name are identical.

### Validation

Before generating a Golden Reference:

- A valid active project must be selected.
- Device Class must be provided.
- Admin Name must be provided.
- A valid image must be uploaded or captured.
- A valid crop must be confirmed.

Validate every requirement on both the client and server where appropriate.

Do not rely exclusively on frontend validation.

---

## 9. Image upload

Support:

- JPG.
- JPEG.
- PNG.
- WEBP.

Use the image validation and configured limits already available in the Phase 1 engine.

Implement:

- File selection.
- Image preview.
- Safe upload handling.
- Replace Image option.
- Clear Image option.
- Corrupt image rejection.
- Unsupported image rejection.
- File size validation.
- Pixel dimension validation.

Do not upload the image to ABBY simply because the user selected it.

The API request must occur only when Generate Golden Reference is explicitly clicked.

Images must not be sent to any external image storage or unauthorized service.

---

## 10. Camera capture

Implement a browser-based camera capture interface using:

```javascript
navigator.mediaDevices.getUserMedia()
```

Required functionality:

- Open Camera.
- Camera preview.
- Select available camera where supported.
- Prefer a rear-facing camera on supported devices.
- Capture Photo.
- Retake Photo.
- Use Photo.
- Close Camera.

Release all camera streams when:

- A photo is accepted.
- The camera modal closes.
- The user navigates away.
- An error occurs.

Handle:

- Camera permission denied.
- Camera unavailable.
- Unsupported browser.
- Camera already in use.
- Insecure browser context.

Document that camera access typically requires localhost or HTTPS.

If the camera fails, image upload must remain available.

Do not use Tkinter or native OpenCV GUI windows.

---

## 11. Manual image cropping

Create a reusable image cropper component using HTML Canvas and vanilla JavaScript.

This component will later be reused in Phase 3.

Required behavior:

- Display the uploaded or captured image.
- Use a crosshair cursor over the crop area.
- Let the user click and drag to define a rectangular region.
- Allow dragging in every direction.
- Display the selected region clearly.
- Darken the area outside the selected crop.
- Preserve the original image aspect ratio.
- Support mouse and touch interactions.
- Support Reset Crop.
- Support Confirm Crop.
- Support changing the selected crop before generation.
- Display a cropped-image preview.

### Coordinate accuracy

The browser may display an image at a smaller size than its actual pixel dimensions.

Correctly transform browser crop coordinates into original image pixel coordinates.

Account for:

- Image scaling.
- Canvas dimensions.
- Device pixel ratio where applicable.
- Image orientation.
- Display offsets.
- Window resizing.
- Portrait and landscape images.

Normalize image orientation consistently before cropping.

Generate the final crop from the original-resolution image, not from a low-resolution browser preview.

Do not perform unnecessary image compression.

The cropped image must contain the target electrical device, device ID and connected upper/lower ferrules.

The confirmed crop becomes the canonical image supplied to the inspection engine.

Show its dimensions to the administrator.

---

## 12. Generate Golden Reference

When the administrator clicks Generate Golden Reference:

1. Validate the form and confirmed crop.
2. Create a server-side draft or generation record.
3. Invoke the existing common inspection engine.
4. Send only the required cropped image through ABBY.
5. Receive the structured extraction result.
6. Validate and preserve the returned metadata.
7. Generate the annotated image using the existing OpenCV engine.
8. Display the result for administrator review.

### Mandatory engine integration

Use the actual existing Phase 1 interfaces.

For example:

```python
from inspection_engine import (
    InspectionEngine,
    InspectionOptions,
)

result = InspectionEngine().inspect_sync(
    cropped_image_bytes,
    InspectionOptions(
        name="golden_reference.jpg",
        verify=False,
        annotate=True,
    ),
)
```

Adapt the implementation to the actual local interface.

Use:

- `result.perception`
- `result.status`
- `result.original_rgb`
- `result.annotated_bgr`
- `result.to_dict()`

Do not call ABBY directly from Django views or JavaScript.

Do not create another AI client.

Do not duplicate prompts or response schemas.

Do not send the entered Device Class as an expected OCR answer that could bias extraction.

Keep `gemini-3.8-flash` as the configured ABBY model unless my existing `.env` explicitly specifies otherwise.

### API configuration

Preserve the existing ABBY integration and `.env` settings.

Do not overwrite my API key.

Do not expose credentials in frontend JavaScript, HTML, browser responses, metadata or logs.

The browser must communicate with Django, and Django must communicate with ABBY through the existing engine.

---

## 13. Generation loading and error handling

Golden Reference generation is an expensive operation.

While processing:

- Disable the Generate Golden Reference button.
- Display a clear loading indicator.
- Show a message indicating image analysis is in progress.
- Prevent duplicate API submissions.
- Prevent accidental submission of incomplete results.
- Keep the application responsive.
- Retain the current form and selected image.

Use Fetch API or an equivalent lightweight Django-compatible approach.

Do not fabricate processing percentages.

Keep API deadlines consistent with the existing engine.

Handle:

- ABBY authentication errors.
- Missing API configuration.
- Network or VPN issues.
- Rate limits.
- API timeout.
- Invalid JSON response.
- Truncated response.
- Unsupported image.
- Unreadable observations.
- Incomplete device detection.
- Internal processing failure.

Display understandable errors without revealing sensitive implementation details.

Where appropriate, provide Retry or Reanalyse actions.

Retrying must not create duplicate submitted references.

No browser page load or automatic refresh should trigger an AI request.

---

## 14. Generated Golden Reference output

After processing, display the original cropped image and the OpenCV annotated image.

Provide an accessible way to inspect or enlarge the images.

The result must be rendered by Django templates and JavaScript using structured application metadata.

Do not use AI to generate HTML, tables or UI components.

### Device information

Display:

| Device Name | Device ID | Device ID Coordinates |
|---|---|---|
| Extracted name | Extracted ID | Pixel coordinates |

Read these from the actual existing perception schema.

The current application schema separates device information and device ID observations:

- `perception.device.name`
- `perception.device.box_px`
- `perception.device_id.text`
- `perception.device_id.box_px`

Handle nullable values safely.

Device bounding box coordinates may also be shown as supplementary read-only information.

### Ferrule information

Display the following exact four-column table:

| Upper Ferrules ID | Upper Ferrules Coordinates | Lower Ferrules ID | Lower Ferrules Coordinates |
|---|---|---|---|

Requirements:

- Upper ferrules ordered from left to right.
- Lower ferrules ordered independently from left to right.
- Use the existing engine's ordering and observation identifiers.
- Preserve the exact extracted OCR text.
- Display canonical pixel coordinates from `box_px`.
- Do not sort alphabetically or numerically by ferrule ID.
- Support different upper and lower ferrule counts.
- Display empty cells where one row contains fewer ferrules.
- Display unreadable text clearly.
- Distinguish unreadable observations from nonexistent observations.
- Display unassigned observations separately as requiring attention.

Use the table only for presentation. A row in this table must not imply that its upper and lower ferrules are electrically paired.

All fields are read-only by default.

### Processing status

Use the existing Phase 1 statuses:

- COMPLETE.
- NEEDS_REVIEW.
- ERROR.

Do not interpret COMPLETE as manufacturing PASS.

Display image quality warnings, ambiguous observations, invalid coordinates and other relevant issues in a compact attention section.

---

## 15. Edit Golden Reference output

Provide an Edit button in the generated result section.

Clicking Edit must enable editing only for:

1. Device Name.
2. Device ID.
3. Upper Ferrule IDs.
4. Lower Ferrule IDs.

The following must remain strictly read-only:

- Device bounding box.
- Device ID bounding box.
- Ferrule coordinates.
- Observation identifiers.
- Ferrule positions.
- Upper/lower assignments.
- Detected ferrule count.
- Image dimensions.
- AI provider.
- Model configuration.
- Original extraction metadata.

Do not allow adding or removing detected ferrules through this label editor.

If a ferrule was missed or its bounding box is incorrect, the administrator must retake the image, change the crop or reanalyse the image.

### Edit controls

Provide:

- Edit.
- Save Changes.
- Cancel.

Cancel must restore the previously saved values.

Save Changes must:

- Validate permitted fields.
- Preserve exact OCR characters.
- Reject invalid input.
- Update the server-side draft.
- Regenerate the OpenCV annotated image.
- Update the result table.
- Preserve the original AI output.
- Record a correction audit.

Use the existing annotation function:

```python
from inspection_engine.annotation import annotate

annotated_bgr = annotate(
    original_rgb,
    corrected_perception
)
```

No AI API call is required for label corrections or overlay regeneration.

This is essential for reducing latency and token usage.

### Manual correction audit

Record:

- Observation ID.
- Field changed.
- Original AI value.
- Previous reviewed value.
- New reviewed value.
- Admin Name.
- Timestamp.
- Source: manual correction.

Maintain the raw AI result and reviewed result separately.

Do not overwrite original AI observations or provenance.

Implement manual correction metadata at the application layer without unnecessarily changing the Phase 1 perception schema.

If a manual correction resolves an OCR warning, update the reviewed state while preserving the original warning and evidence.

Never clear spatial, visibility or detection issues merely because OCR text has been edited.

### Server-side enforcement

Do not accept unrestricted metadata JSON from the browser.

Accept only whitelisted label changes mapped to existing observation IDs.

Reconstruct the reviewed result server-side from the stored draft.

Reject coordinate changes or tampered observation identifiers.

---

## 16. Reanalyse and targeted verification

Provide a Reanalyse option for cases where the extracted result is unsuitable.

Reanalyse must:

- Use the currently confirmed crop.
- Require an explicit user action.
- Create a new extraction attempt.
- Preserve the previous extraction for audit until the draft is discarded.
- Invalidate stale manual edits when necessary.
- Update the displayed result.

Where appropriate, expose an optional Verify Unclear Labels action using the existing Phase 1 verification functionality.

Prefer the existing bounded verification mechanism.

Do not implement a second verification pipeline.

Do not automatically perform multiple complete extractions for every image.

The normal Golden Reference generation should use one primary API extraction call, excluding necessary retries.

Manual editing, saving, rendering, project selection and reference submission must not trigger ABBY API calls.

---

## 17. Submit Golden Reference

Provide a Submit Golden Reference button.

Submission must be allowed only when:

- A valid active project is selected.
- Device Class is provided.
- Admin Name is provided.
- A valid processed image exists.
- The server-side draft is valid.
- Device Name and Device ID are confirmed.
- Required ferrule IDs are confirmed.
- Required bounding boxes are valid.
- Unresolved structural or visibility issues do not make the reference unreliable.
- The administrator has explicitly confirmed the reference.

An intentionally empty upper or lower ferrule row is valid if its visibility and empty state have been established.

A hidden or partially observed row is not equivalent to an empty row.

Do not allow an ERROR result to become a Golden Reference.

A NEEDS_REVIEW result may be submitted only after permitted manual corrections resolve the relevant OCR issues and the remaining data satisfies Golden Reference acceptance rules.

Unresolved duplicate detections, missing coordinates, multiple target devices, uncertain ferrule assignment or incomplete visibility must block submission and require reanalysis or recapture.

Do not silently override warnings.

### Submission behavior

After successful submission:

- Persist the Golden Reference in SQLite.
- Save the original cropped image.
- Save the annotated image.
- Save the complete reviewed metadata.
- Preserve original AI metadata.
- Save the correction audit.
- Save provider and performance metadata.
- Update the Submitted Golden References table.
- Display a success message.
- Clear Device Class.
- Clear Description.
- Clear selected image and crop.
- Clear generated output.
- Retain selected Project.
- Retain Admin Name.

This allows the administrator to submit several Golden References consecutively for different device classes.

Prevent duplicate submissions from repeated clicks, concurrent requests or page refreshes.

Submission must be idempotent for the same completed draft.

---

## 18. Golden Reference uniqueness and versioning

For Phase 2, use the following rule:

One active Golden Reference per project and Device Class.

Allow the same Device Class in different projects.

Prevent accidental duplicate classes within the same project.

Normalize class names for uniqueness while preserving their display names.

For example:

```text
Project A / VMR
Project A / Contactor
Project B / VMR
```

These are valid distinct configurations.

If a Golden Reference already exists for a class, clearly inform the administrator.

Do not silently overwrite the existing reference.

Design the database and storage model to support versioned replacement later.

If replacement functionality is implemented in this phase, it must require an explicit Replace Golden Reference confirmation, create a new immutable version and preserve the previous version.

Otherwise, reject duplicate active references and defer replacement to a later phase.

Use a database constraint to enforce one active reference per project and class.

Do not rely only on frontend duplicate checking.

---

## 19. Submitted Golden References section

After selecting a project, display all submitted active Golden References belonging to that project.

Required columns:

- Device Class.
- Device Name.
- Device ID.
- Admin Name.
- Submitted Date and Time.
- Status.
- View action.

Sort records from newest submission to oldest.

The records must update after a successful submission without requiring manual refresh.

When clicking View, show:

- Original cropped image.
- Annotated image.
- Device information.
- Upper/lower ferrule table.
- Reference version.
- Admin Name.
- Description.
- Submission timestamp.
- Relevant metadata.

Submitted Golden References must be read-only.

The draft editor must not silently modify previously submitted reference evidence.

Provide a clear empty state when no Golden References exist.

---

## 20. Database design

Use Django ORM and SQLite.

Introduce only the models necessary for the current phase and future compatibility.

### Project

Suggested fields:

- Internal primary key or UUID.
- Name.
- Normalized name.
- Description.
- Storage identifier.
- Active status.
- Created timestamp.
- Updated timestamp.
- Archived timestamp.

### DeviceClass

Suggested fields:

- Internal identifier.
- Project foreign key.
- Class name.
- Normalized class name.
- Storage identifier.
- Created timestamp.

Enforce uniqueness per project.

### GoldenReference

Suggested fields:

- Internal identifier.
- Project relationship through DeviceClass or an equivalent consistent relationship.
- Device class.
- Reference version.
- Active status.
- Admin Name.
- Description.
- Device Name.
- Device ID.
- Original image path.
- Annotated image path.
- Metadata path.
- Schema version.
- Original perception JSON.
- Reviewed perception JSON.
- Processing metadata.
- Submitted timestamp.
- Source draft identifier.

Avoid redundant foreign keys that could become inconsistent.

### GenerationDraft

Suggested fields:

- UUID.
- Project.
- Device Class input.
- Admin Name.
- Description.
- Input image reference.
- Input image hash.
- Original AI result.
- Reviewed result.
- Processing status.
- Annotation path.
- Draft state.
- Revision number.
- Created timestamp.
- Updated timestamp.
- Expiry timestamp.

Use suitable draft states such as:

```text
PROCESSING
READY
NEEDS_REVIEW
ERROR
SUBMITTED
DISCARDED
```

### CorrectionAudit

Suggested fields:

- Draft or reference relationship.
- Observation ID.
- Field name.
- Original value.
- Updated value.
- Admin Name.
- Timestamp.

Admin Name is a manually entered attribution field, not an authenticated identity. Do not pretend that entering a name constitutes authentication.

Keep the data model ready for future application authentication.

Create and apply safe Django migrations.

Do not delete existing project data, Phase 1 output or user-provided files.

---

## 21. Inspection History storage foundation

Create the permanent Golden Reference storage foundation now, even though the full Inspection History page belongs to Phase 6.

The required folder hierarchy is:

```text
ABB_PanelSight/
└── Inspection History/
    └── <Project Name>/
        └── <Device Class>/
            ├── Images/
            │   ├── 0000_golden_reference.jpg
            │   └── 0000_golden_reference_annotated.jpg
            │
            └── Metadata/
                └── 0000_golden_reference.json
```

The Golden Reference must be numbered `0000` or otherwise remain the first identifiable reference record.

The base image and corresponding metadata must have matching filenames.

The annotated image may use an `_annotated` suffix.

Use safe storage names derived from project and class names, with stable unique identifiers where necessary.

Handle Windows-specific restricted filenames and characters.

Preserve human-readable folder names wherever safely possible.

The canonical original image must retain the same dimensions and orientation used for coordinate calculation.

Avoid additional lossy compression where possible. PNG may be used when necessary to preserve canonical pixel evidence.

If reference replacement is implemented, use version-specific filenames or subdirectories without overwriting the original `0000` reference.

### Metadata content

Include:

- Project identifier and name.
- Device Class identifier and name.
- Golden Reference identifier.
- Version.
- Admin Name.
- Description.
- Submission timestamp.
- Original image filename.
- Annotated image filename.
- Image hashes.
- Original AI perception.
- Reviewed perception.
- Manual corrections.
- Coordinate conventions.
- Processing warnings.
- Provider and model information.
- Prompt version.
- Performance metrics.
- Application metadata schema version.

Keep the embedded existing perception structure compatible with `panelsight.perception.v1`.

Introduce a separate application-level Golden Reference metadata schema instead of unnecessarily changing the Phase 1 contract.

---

## 22. File storage and consistency

Maintain two distinct storage categories:

### Temporary drafts

Temporary images and extraction data associated with unsubmitted references.

These may be stored under:

```text
data/drafts/<draft_uuid>/
```

### Permanent reference records

Submitted Golden References stored inside the Inspection History hierarchy.

Do not mix temporary unsubmitted drafts with permanent inspection records.

### Reliability requirements

- Use safe paths.
- Use atomic file writes.
- Prevent path traversal.
- Prevent accidental file overwrite.
- Preserve immutable submitted evidence.
- Prevent duplicate folder identifiers.
- Handle file write failures.
- Handle database transaction failures.
- Implement cleanup for abandoned drafts.
- Do not delete submitted reference files during draft cleanup.

Database transactions do not automatically roll back filesystem writes.

Implement staged file writes, validated publication, compensating cleanup and recovery handling where required.

A failed submission must not leave a visible database record pointing to nonexistent files.

A failed submission must not destroy existing Golden References.

Only report successful submission after the required records and files have been persisted successfully.

---

## 23. Reusable application components

Phase 3 will reuse most of this page's functionality.

Design shared components for:

- Project dropdown.
- Image upload.
- Camera capture.
- Manual image cropper.
- Perception service integration.
- Processing indicator.
- Original and annotated image preview.
- Device information table.
- Upper/lower ferrule table.
- Label editing.
- Manual correction audit.
- Error and warning rendering.

The future Image Preparation and Inspect page should be able to reuse these components without copying entire files or duplicating business logic.

Keep Golden Reference-specific logic separate from generic perception and image preparation logic.

---

## 24. State management and application reliability

Use explicit server-side draft state and revision tracking.

Correctly handle these situations:

- Selecting another project.
- Changing Device Class after generation.
- Uploading another image.
- Changing the confirmed crop.
- Retaking a photo.
- Generating a reference again.
- Editing labels.
- Cancelling edits.
- Submitting a reference.
- Archiving a selected project.
- Refreshing the page.
- Navigating away and returning.
- Network interruption.
- Multiple browser tabs.
- Stale API responses.

A generated result must always remain bound to the exact input image and crop from which it was extracted.

Changing the image or crop must invalidate the previous extraction.

Changes to project or Device Class must require explicit draft rebinding or regeneration according to a consistent server-side rule.

Never allow an old result to be submitted against an unintended project, image or class.

Use draft revision identifiers to reject stale updates.

Do not store large image Base64 strings or complete metadata in browser cookies.

Preserve unsaved form state where reasonable.

---

## 25. Security requirements

Implement foundational application security:

- Django CSRF protection.
- Server-side validation.
- Safe template escaping.
- ORM-based database access.
- Secure file handling.
- Image upload limits.
- Path traversal prevention.
- Whitelisted editable fields.
- Safe JSON serialization.
- Secret management through `.env`.
- TLS verification for ABBY.
- Duplicate request prevention.
- Bounded request concurrency.
- Redacted error messages.
- Session-bound draft ownership.
- Safe HTTP methods.

All state-changing operations must use appropriate POST requests and CSRF protection.

Do not expose the permanent history directory as an unrestricted public static directory.

Serve images through controlled application routes that validate requested identifiers and resolved file paths.

For this local MVP, default to localhost access unless explicitly configured otherwise.

Document that authentication, authorization and deployment hardening are required before exposing the application to other users or networks.

Do not implement a fake authentication system.

Update `.gitignore` to exclude:

- `.env`
- SQLite runtime databases.
- Temporary draft data.
- Generated inspection output.
- Inspection History records.
- Uploaded industrial images.
- Python caches.
- Virtual environments.

Do not remove existing ignored or tracked files without justification.

---

## 26. Performance optimization

Reuse all applicable Phase 1 optimizations.

Specifically:

- One common perception engine.
- ABBY API requests only when necessary.
- Compact existing prompts.
- Structured JSON responses.
- Local validation.
- OpenCV-generated overlays.
- Deterministic table rendering.
- Bounded asynchronous verification.
- Image preprocessing and resolution control.
- Existing timeout and retry configuration.
- Existing performance metrics.

Do not add unnecessary AI calls for:

- Project creation.
- Form validation.
- Device Class selection.
- Image preview.
- Manual cropping.
- Label editing.
- Annotation regeneration.
- Golden Reference submission.
- Submitted reference viewing.

Preserve existing gateway capability settings.

Do not assume ABBY supports native Gemini response_schema, thinking controls or caching unless already verified.

Avoid holding SQLite write transactions open during ABBY network requests.

Use short database transactions around actual persistence operations.

---

## 27. Testing requirements

Preserve and run all existing Phase 1 offline tests.

Add meaningful Phase 2 tests covering:

### Project management

- Successful project creation.
- Blank project names.
- Duplicate project names.
- Case-insensitive uniqueness.
- Project persistence.
- Project archiving.
- Active project filtering.
- Preservation of archived reference data.

### Image preparation

- Valid upload.
- Invalid upload.
- Corrupted image.
- Image size limits.
- Image orientation.
- Crop coordinate mapping.
- Portrait and landscape cropping.
- Replaced image invalidating generated results.

### Engine integration

- Successful mocked ABBY extraction.
- Existing engine interface usage.
- API failures.
- ERROR results.
- NEEDS_REVIEW results.
- Duplicate generation requests.
- Stale generation responses.
- Correct persistence of returned metadata.

### Manual correction

- Editing Device Name.
- Editing Device ID.
- Editing upper/lower ferrule IDs.
- Rejecting coordinate changes.
- Rejecting invalid observation IDs.
- Preserving original AI metadata.
- Recording manual correction audit.
- Regenerating annotations without ABBY.
- Cancelling edits.
- Rejecting stale draft revisions.

### Golden Reference submission

- Successful submission.
- Missing required fields.
- Invalid bounding boxes.
- Unresolved OCR.
- Corrected OCR.
- Unassigned ferrules.
- Partial or hidden ferrule rows.
- Intentionally empty ferrule rows.
- Duplicate Device Class.
- Archived project.
- Duplicate submission.
- File write failure.
- Database failure.
- Metadata and image filename consistency.
- Preservation of existing references.
- Correct form reset after submission.

### Application security

- CSRF enforcement.
- Path traversal rejection.
- Untrusted metadata rejection.
- Access to another session's draft.
- Secret redaction.
- Safe rendering of extracted text.

### Frontend workflow

Test the complete administrator workflow using browser automation if an appropriate local testing facility is available.

Camera hardware interaction can be manually validated where browser automation cannot access actual hardware.

Do not require a live ABBY API key for offline tests.

Use mocked engine responses and existing synthetic fixtures.

Do not claim mocked tests prove actual AI accuracy.

---

## 28. Complete administrator SOP

The final application must support this exact workflow:

```text
Open ABB PanelSight
        |
Inspection Setup
        |
Create Project
        |
Select Project
        |
Enter Device Class
        |
Enter Admin Name
        |
Enter Optional Description
        |
Upload or Take Photo
        |
Manual Crosshair Crop
        |
Confirm Crop
        |
Generate Golden Reference
        |
Existing Phase 1 Inspection Engine
        |
ABBY API + gemini-3.8-flash
        |
Structured Observations
        |
OpenCV Annotation
        |
Display Read-only Output
        |
Admin Reviews Result
        |
Edit Incorrect OCR if Required
        |
Regenerate Overlay Locally
        |
Confirm Golden Reference
        |
Submit Golden Reference
        |
Save Database + Images + Metadata
        |
Update Submitted References
        |
Clear Device-specific Fields
        |
Create Next Golden Reference
```

Project selection and Admin Name must remain available after submission.

---

## 29. Implementation order

Execute in the following sequence:

1. Analyze the local repository.
2. Run Phase 1 baseline tests.
3. Establish Django application foundation.
4. Implement shared settings and database configuration.
5. Create database models and migrations.
6. Implement base layout and sidebar.
7. Implement project creation and archiving.
8. Implement image upload component.
9. Implement camera capture.
10. Implement manual image cropper.
11. Integrate the existing common inspection engine.
12. Implement server-side generation drafts.
13. Implement generated result rendering.
14. Implement restricted label editing.
15. Implement local OpenCV overlay regeneration.
16. Implement correction audit.
17. Implement Golden Reference acceptance rules.
18. Implement permanent storage.
19. Implement Golden Reference submission.
20. Implement submitted reference records and viewing.
21. Test all direct and indirect workflows.
22. Run Phase 1 regression tests.
23. Resolve discovered issues.
24. Update documentation.

Do not stop at architectural planning or mockup generation.

Implement all necessary files, migrations, templates, static assets, services and tests directly inside the existing project.

---

## 30. Scope restrictions

Do not implement these subsequent phases yet:

- Phase 3: Image Preparation and Inspect.
- Phase 4: Comparison Engine.
- Phase 5: Inspection Result and Review.
- Phase 6: Complete Inspection History page.
- Phase 7: Comprehensive optimization and production validation.

Do not implement:

- Manufacturing PASS/FAIL classification.
- Panel inspection records.
- Associate inspection workflow.
- Ferrule comparison algorithms.
- Missing/extra ferrule verification against Golden References.
- Analytics dashboards.

Only establish reusable architectural foundations required for future phases.

Keep Phase 2 focused.

---

## 31. Definition of done

Phase 2 is complete when:

- Django application starts successfully.
- Inspection Setup is the default page.
- Sidebar displays all four planned modules.
- Projects can be created and archived.
- Project dropdowns update correctly.
- Images can be uploaded.
- Camera capture works on supported browsers.
- Manual crosshair cropping works.
- Cropped images are correctly supplied to the existing engine.
- ABBY remains the sole AI provider.
- Golden Reference observations are displayed accurately.
- OpenCV annotated images are displayed.
- Upper and lower ferrules are sorted from left to right.
- Only permitted label fields are editable.
- Coordinates cannot be modified through the editor.
- Manual corrections are audited.
- Annotation regeneration does not consume API calls.
- Golden References can be submitted.
- Invalid references cannot be silently submitted.
- Multiple device classes can be registered under one project.
- Reference records persist after application restart.
- Submitted reference records are displayed.
- Original images and corresponding metadata are stored in the required folder hierarchy.
- Existing Phase 1 functionality remains intact.
- Automated regression and Phase 2 tests pass, with actual results reported.
- No unauthorized AI uploads or secret exposure occurs.
- Shared components are ready for Phase 3.

Live ABBY extraction and real camera behavior must be reported separately from offline automated testing.

---

## 32. Final delivery requirements

After completing implementation, provide a concise implementation report containing:

- Existing Phase 1 components reused.
- New functionality implemented.
- Files created.
- Files modified.
- Database models and migrations.
- Application architecture.
- Golden Reference storage architecture.
- Installation commands.
- Migration commands.
- Application startup commands.
- Actual Phase 1 regression test results.
- Actual Phase 2 test results.
- Manual testing requirements.
- Known issues and limitations.
- Any deviations from this specification.
- Readiness assessment for Phase 3.

Provide the correct Windows PowerShell commands for the existing virtual environment.

Expected startup workflow should be equivalent to:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

.\.venv\Scripts\python.exe manage.py migrate

.\.venv\Scripts\python.exe manage.py runserver
```

Open the application at:

http://127.0.0.1:8000/

Adapt commands to the actual local environment.

Do not overwrite my existing `.env`.

Do not expose or print my ABBY API key.

Do not reset the database.

Do not delete unrelated files.

Do not create a new Git branch.

Do not push changes to GitHub.

Do not create a pull request.

Do not generate a downloadable ZIP or portable application package.

Work directly inside my existing local project directory.

**Primary objective: Build a complete, professional, accurate and reliable Inspection Setup workflow on top of the existing Phase 1 Common Inspection Engine, while establishing reusable foundations for all remaining development phases.**