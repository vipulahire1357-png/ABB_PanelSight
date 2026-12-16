# Offline validation

All commands run from the project root with the local Python environment. Keep real images, labels, predictions and reports in approved restricted storage outside Git. The example manifest is illustrative and its zero hash must be replaced.

Generate new synthetic fixtures in a directory that does not already exist.

```powershell
.\.venv\Scripts\python.exe -m validation.evaluate make-synthetic --destination validation/local/demo
.\.venv\Scripts\python.exe -m validation.evaluate validate --manifest validation/local/demo/manifest.json
.\.venv\Scripts\python.exe -m validation.evaluate perception --manifest validation/local/demo/manifest.json --predictions validation/local/demo/predictions --split test
.\.venv\Scripts\python.exe -m validation.synthetic_comparison --destination validation/local/comparison-demo
.\.venv\Scripts\python.exe -m validation.comparison --manifest validation/local/comparison-demo/comparison.json --split test
.\.venv\Scripts\python.exe -m validation.benchmark --suite all
```

The perception manifest binds each image by SHA-256 and groups panels and capture sessions into a single split. Annotation JSON contains the image filename, a device with pixel `box` and `id_box`, and upper and lower ferrule lists with `id`, `box` and `visibility`. Coordinates use orientation-corrected, half-open pixel boxes. Visibility is visible, occluded, partial or unreadable. Each prediction is a perception object or an object with a `perception` field in a file named `<sample-id>.json`. Its image hash must match.

The comparison manifest uses version `panelsight.comparison_dataset.v1`, a relative `dataset` path and a `cases` list. Each case contains `sample_id`, `expected_status`, `expected_defects`, and relative paths `reference_metadata`, `inspection_metadata`, `reference_image`, `inspection_image`. The inspection image must match the annotated sample hash. The engine validates the reference binding. Label every sample, including uncertain cases.

The generated schema lives in `dataset_schema.json`. Regenerate it with `python -m validation.evaluate schema`. Synthetic fixtures exercise software paths and cannot establish industrial accuracy. The synthetic comparison labels come from the scenario generator.

Use `python -m validation.audit_snapshot --database <path> --evidence <path>` to audit a read-only SQLite snapshot against existing evidence. Only the temporary database copy is migrated. The standard `manage.py audit_evidence` command audits the configured, already-migrated database.

The loopback production smoke check and tracked-file scan run with `python -m validation.production_smoke` and `python -m validation.repository_audit`. The opt-in `python -m validation.dependency_audit --online` queries public PyPI advisory metadata for an explicit list of public packages. It does not replace an approved enterprise vulnerability scanner.
