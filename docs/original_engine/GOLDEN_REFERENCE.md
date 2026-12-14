# Golden Reference

Schema: `references/golden_reference.schema.json` (`panelsight.reference.v1`, generated from the Pydantic model).
Example: `references/example_reference.json` - **ILLUSTRATIVE DEMONSTRATION DATA, NOT AN APPROVED ABB
CONFIGURATION** (`approval.status = demo_unapproved`). Lower-row terminal identities are intentionally null.

## Fields

| Field | Meaning |
| --- | --- |
| `reference_id`, `revision`, `title` | Identity; SHA-256 of the canonical JSON is recorded with each inspection |
| `approval` | `approved` (requires `approved_by`, `approved_at`, `document_ref`), `draft`, `demo_unapproved` |
| `device` | `device_type`, optional printed `type_marking`, exact `device_id_label` |
| `normalization` | Explicit rules applied to expected AND detected text: NFKC, dash unification, whitespace, case. No OCR character substitution (O/0, I/1 ...) ever. |
| `rows[]` | `row_id`, `roi_type`, `reading_order`, `terminal_identity_basis`, `expected_orientation`, `required_checks`, `positions[]` |
| `positions[]` | 1..N physical position in reading order, optional `terminal_id`, `expected_ferrule` |
| `required_coverage` | ROI types that must be present for PASS |

Validation rules: positions 1..N without gaps; unique labels and terminal IDs per row;
`terminal_assignment` requires `terminal_identity_basis=terminal_marking` and `terminal_id` on every
position; `orientation` requires `expected_orientation`; every row type must be in `required_coverage`.

## Checks

| Check | Logic | Outcome |
| --- | --- | --- |
| device_type / device_id | normalized equality | MATCH / FAIL (INCORRECT_DEVICE[_ID]) / REVIEW (unreadable, missing, conflicting) |
| ferrule_label (count == N) | per position | MATCH / FAIL INCORRECT_FERRULE / FAIL INCORRECT_POSITION (label of another position) / REVIEW UNREADABLE_LABEL |
| ferrule_label (count != N) | set-based | FAIL EXTRA/INCORRECT for readable unexpected labels; REVIEW CANDIDATE_COUNT_MISMATCH / MISSING_FERRULE_EVIDENCE |
| terminal_assignment | legible terminal marking T carries ferrule expected for T | MATCH / FAIL INCORRECT_TERMINAL_ASSIGNMENT / REVIEW TERMINAL_UNVERIFIED |
| position | terminal marking at position equals expected terminal | FAIL INCORRECT_POSITION |
| sequence | full readable order vs expected | MATCH / FAIL INCORRECT_SEQUENCE / REVIEW SEQUENCE_UNVERIFIED |
| orientation | observed vs expected | MATCH / FAIL / REVIEW ORIENTATION_UNVERIFIED |
| duplicates | same label twice | FAIL DUPLICATE_FERRULE |
| multi-image | same row in several images | readable fills unreadable; differing readable labels -> REVIEW CONFLICTING_OBSERVATIONS |
| supplementary ROI | overlapping candidate with different reading | REVIEW CONFLICTING_OBSERVATIONS |
| coverage | required ROI types present | REVIEW INCOMPLETE_COVERAGE |

Principles: a missing detection is not proof of absence; proximity is not proof of connectivity;
unverified relationships -> REVIEW.

## Authoring and approval

1. Copy the example, set real identity/labels from the approved wiring documentation.
2. Validate: `python -c "from panelsight.domain.reference import load_reference; load_reference('references/x.json','production')"`.
3. Quality approval: set `approval.status=approved` with approver, date and document reference.
4. Any change requires a new `revision`; the hash change invalidates caches automatically.
