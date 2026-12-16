# Phase 7 · Optimization and production readiness

Phase 7 retains the common perception engine, deterministic comparison engine and existing Django workflows. The release classification is **PRODUCTION ACCEPTANCE PENDING**.

## Changes

The [application audit](../reports/phase7_audit.md) records prioritized findings and fixes. Reference submission now validates the canonical image binding and claims publication. Status corrections are persisted with their revision history. Incomplete or malformed model output is handled conservatively. Comparison summaries verify report identity and file integrity.

The web adapter uses process-wide admission for ABBY work. The client retains its connection pool and request semaphore, with deadline accounting including wait time. The engine reuses the decoded RGB image during preprocessing. SQLite attempt allocation acquires a write lock before reading the counter. Review queries and cached compact report headers reduce repeated work.

Production settings require a secret, explicit hosts, private storage and authentication. Project grants distinguish administrators, associates and quality reviewers. The loopback Waitress server supports a specifically trusted reverse proxy. Evidence auditing, hashed backups, isolated restoration, request IDs, stage timing and health checks are available.

## Perception and comparison decisions

The extraction and verification prompts remain at `extract.v1` and `verify.v1`. The primary prompt extracts physical observations independently of the Golden Reference. The normal web workflow leaves targeted verification disabled. The existing optional verifier uses validated boxes, a configurable call cap and a shared deadline, and preserves conflicting candidates.

The existing gateway request format, model, default output ceilings and image settings remain unchanged. Strict schema, reasoning and caching capabilities lack authorized gateway validation. No token savings or prompt accuracy improvements are claimed. Set-of-Mark is limited to the optional marked crop workflow. No reference-derived markers are used to infer unseen objects.

Image quality scores remain provisional warnings. Invalid images, unsafe dimensions and completely uniform images are rejected before the gateway call. The image experiment measured time and encoded size across resolutions and JPEG qualities. It did not measure OCR accuracy, so no quality defaults changed.

The comparison algorithm retains its thresholds. Completeness checks were tightened for invalid or missing response fields and references. Synthetic comparison tests still send several missing-ferrule cases to REVIEW. Calibration requires approved ground truth.

## Evidence

The [performance comparison](../reports/performance_comparison.md) records baseline and optimized measurements. The [validation report](../reports/validation_report.md) covers synthetic checks and the browser workflow. The [release checklist](../reports/release_checklist.md) records completed and pending gates. The [file inventory](../reports/file_inventory.md) lists modified and added files.

The [production assessment](PRODUCTION_READINESS.md), [deployment guide](DEPLOYMENT_GUIDE.md), [validation SOP](VALIDATION_SOP.md), [backup guide](BACKUP_AND_RECOVERY.md) and [security review](SECURITY_REVIEW.md) describe the remaining work.
