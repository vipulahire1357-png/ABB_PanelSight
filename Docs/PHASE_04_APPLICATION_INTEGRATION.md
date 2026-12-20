# Phase 4 application workflow

## Architecture

New Golden References use hierarchical perception. Submission saves the original and reviewed
perception, correction audit, canonical crop, spatial evidence, terminal model, spatial
configuration and any optional adaptive verification. Every new version has its own reference
ID and immutable files. Existing references remain available for historical inspections.

An inspection uses the selected reference's perception version and spatial configuration.
Legacy references continue through the legacy engine. Compatible hierarchical evidence goes
to the deterministic Phase 4 engine. Mixed schemas produce an error. Comparison makes no
AI requests. Reports retain independent device, label, row, slot and finding records.
The results page includes interactive locations and an OpenCV annotation. Solid outlines
represent observations and dashed outlines represent projected expectations.

The application stores comparison revisions and their fingerprints in the database and
exports JSON and a hashed OpenCV annotation alongside the inspection. An administrator's absence review creates a bound
attestation and a new comparison revision. Historical reports remain available.

## Setup and manual verification

1. Install the existing project dependencies and run `manage.py migrate`.
2. Enable authentication with `PANELSIGHT_REQUIRE_AUTH=1`. Create a superuser with
   `manage.py createsuperuser`, then assign project administrator and inspector roles in
   Django admin under Project access.
3. In Inspection Setup, generate a reference from a crop. Resolve the yellow device labels
   and review each device. Open Terminal configuration review. Adjust the device-relative
   intervals, capacities and expected counts, then confirm each reviewed row. Rows without
   confirmation remain provisional.
4. Submit an inspection against that exact reference. Review the verdict, device and terminal
   tables, findings and annotation. For a suspected absence, an authorized project
   administrator can review the dashed region and explicitly confirm that it is visible and
   empty. The application records the statement and compares again.
5. Use Create new version on the latest reference to approve a replacement. This also
   provides a path for older hierarchical references that lack Phase 4 evidence. A fresh
   crop and review are required. Existing reference versions and inspections are preserved.

The migrations add absence records, optional draft verification fields, reference
versions and comparison annotation paths and hashes. Existing references receive version 1.
Migration 0010 changes the uniqueness constraint to include the version.

## Configuration

The optional `PANELSIGHT_HIERARCHICAL_COMPARISON_CONFIG` environment variable points to a
Phase 4 configuration JSON. The example is in
`Docs/hierarchical_comparison_config.example.json`. The legacy configuration remains under
`PANELSIGHT_COMPARISON_CONFIG`.

Set `PANELSIGHT_ADAPTIVE_VERIFICATION_CONFIG` to an AdaptiveConfig JSON to opt into the
existing bounded Phase 3 inference workflow. Its `enabled` flag controls targeted calls.
Without this setting, the application uses the existing single primary inference. Stored
verification is checked against its perception and spatial source before comparison.

The offline CLI accepts `python -m comparison_engine compare --help` for both schemas.
For hierarchical input, provide the reference and inspection metadata and images together
with `--reference-spatial`, `--inspection-spatial`, `--slot-model` and the matching
`--spatial-config`. Optional verification and trusted administrator attestation files
can be supplied through the corresponding arguments. The standalone CLI trusts the operator
to authorize any supplied attestations.

## Validation

Run the project virtual environment with live tests disabled. On Windows, use a fresh
temporary base if the default pytest temporary directory is inaccessible.

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
.\.venv\Scripts\python.exe -m pytest -q tests/hierarchical_comparison
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

The comparison thresholds remain engineering defaults. Validate them on representative,
independently reviewed panel images before relying on production verdicts.
