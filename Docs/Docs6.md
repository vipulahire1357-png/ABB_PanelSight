# Phase 6 — Inspection History

## Architecture

Inspection History is a read-only browser for registered permanent evidence. `webapp/services/history.py` resolves and validates stored evidence roles. `webapp/history_views.py` provides selection, folder listings, previews, and individual downloads. The existing Phase 5 report displays an exact comparison revision when opened from history. No history model, evidence copy, comparison algorithm, or AI request is introduced.

## Workflow

Open `/history/`, select a project and device class, and choose **Open**. The class directory contains Images, Metadata, and Comparisons. Breadcrumbs return to the project, class directory, or history selection. Folder search accepts a filename or panel ID and preserves leading zeros. Listings use 25 inspection groups or comparison revisions per page.

Images and Metadata put the Golden Reference first, followed by every physical inspection in submission order. Each image links to the metadata of its exact database record. Metadata links back to that record's canonical image. Comparisons group revisions by panel and physical attempt. Attempts without a comparison are listed separately with their own pagination. A new comparison revision never becomes a new physical inspection.

The project selector includes archived projects. Operational project selection and new submissions retain the existing active-project restrictions. Opening historical evidence does not reactivate a project. Class selection uses the exact Golden Reference UUID and validates its project relationship.

## Storage and indexing

The browser uses `Project`, `GoldenReference`, `Inspection`, and `ComparisonResult` records. It resolves the existing `REFERENCE_ROOT` with the project's stored folder UUID and reference UUID. The existing sanitized directory names and file paths remain unchanged. No directories are created when browsing. Unsubmitted drafts, temporary files, and unregistered files are never listed.

Listings check path safety and file existence without reading image contents. **Present · unchecked** means only that the registered path exists. Opening or downloading a file performs bounded integrity checks. The original source, canonical crop, and annotation retain their distinct roles and original filenames.

## Viewing and downloading

The image preview preserves aspect ratio and offers zoom, reset, and enlargement. Files load only when opened. Downloads stream the verified original bytes with the stored filename and appropriate content type. The server never recompresses images or reserializes a file for an original download.

Metadata previews format the stored JSON, provide expandable sections, and support copying the formatted text. Previews are limited to 2 MiB of original JSON. Larger valid files remain downloadable. The submitted metadata includes original and reviewed perception, correction history, warnings, hashes, and provider metrics where recorded. The submission's original pending comparison status remains unchanged.

Comparison records show their revision, status, algorithm and configuration versions, fingerprint, and result hash. **View report** opens the existing Phase 5 review in read-only history context. **Back to History** retains the exact project, class, comparison folder, search, and page. An unavailable or corrupt export is distinguished from a validated database snapshot. A database JSON preview is explicitly labelled and is never offered as the original file.

## Integrity and security

All routes use validated UUIDs and allowlisted record types, roles, and actions. Stored paths must resolve to the expected project, reference, and role directory. Symlinks and Windows junctions that redirect a registered path are rejected. File checks use bounded streaming hashes, content validation, image size limits, and stored metadata identity. Linked submission and comparison hashes are checked where available. Comparison JSON also passes the existing Phase 5 result validation.

Missing files return an unavailable state. Integrity failures return an error and preserve the evidence. Other independently valid records remain accessible. No automatic repair, import, regeneration, deletion, or comparison retry occurs in history. The browser never accepts a filesystem path. Downloads use safe filenames, private no-store caching, and nosniff headers. Templates escape JSON and OCR values.

The application remains a local deployment without authenticated user roles. Entered administrator and associate names are attribution only. Protect the database and evidence directory with operating-system permissions and backups. Add authentication, authorization, and TLS before exposing the application to other users or networks.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| GET | `/history/` | Select a project and reference |
| GET | `/history/projects/<project-uuid>/references/` | List submitted references for a project |
| GET | `/history/<project-uuid>/<reference-uuid>/` | Class directory |
| GET | `/history/<project-uuid>/<reference-uuid>/<folder>/` | Images, metadata, or comparisons |
| GET | `/history/<project-uuid>/<reference-uuid>/evidence/<kind>/<record-uuid>/<role>/<action>/` | View or download a registered file |

Evidence kinds are `reference`, `inspection`, and `comparison`. Roles are `source`, `canonical`, `annotated`, `metadata`, and `json` where applicable. Actions are `view` and `download`. The `database=1` view of comparison JSON is a labelled database snapshot. The `history=1` context on a Phase 5 report suppresses retry and preserves a safe history return link.

## Testing

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pytest -q -rs tests/test_inspection_history.py --basetemp .pytest-tmp-phase6-review
.\.venv\Scripts\python.exe -m pytest -q -rs --basetemp .pytest-tmp-phase6-regression
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/history/`. Tests use temporary synthetic evidence. The physical symlink test may skip when Windows denies symlink creation. A simulated junction resolution test runs independently. Manually verify image readability, clipboard permissions, browser zoom, and representative archived records on the target workstation.

## Limitations and readiness

File availability is checked on listing and integrity is verified on access. A valid database comparison can remain available when its export is missing. Live industrial evidence and camera or ABBY behavior require authorized site validation. There is no bulk export, file repair, retention policy, or production access control. Phase 6 supplies the read-only evidence browser needed for future validation work. Phase 7 remains unimplemented.
