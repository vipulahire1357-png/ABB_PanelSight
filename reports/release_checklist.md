# Release checklist

**Classification · PRODUCTION ACCEPTANCE PENDING**

## Local engineering checks

- [x] Review the initial repository and record the test baseline.
- [x] Preserve existing workflows and add regression tests for access, publication, corruption and recovery.
- [x] Run Django checks, migration consistency checks and the offline regression suite.
- [x] Exercise synthetic browser workflows and offline evaluation.
- [x] Check the isolated production server and backup and restore commands.
- [x] Measure synthetic comparison, preprocessing and SQLite workloads.
- [x] Document known limitations and configuration requirements.
- [x] Review and snapshot the local database with no registered evidence before applying the additive Phase 7 migration.

## Deployment and acceptance

- [ ] Review the temporary audit snapshot retention noted in the [validation report](validation_report.md).
- [ ] Confirm the actual evidence directory and audit populated records.
- [ ] Stop writers, create and verify an approved backup, then authorize any migrations on the deployment database.
- [ ] Provision individual accounts and project grants, and verify access with the deployment identity policy.
- [ ] Obtain ABB IT and information-security approval for hosting, TLS, proxy, secret storage, network access and retention.
- [ ] Verify production filesystem publication, evidence permissions, backup recovery and monitoring.
- [ ] Collect authorized representative ground truth and approve split integrity and quality labels.
- [ ] Calibrate comparison and quality thresholds using calibration data, freeze the configuration, and evaluate the held-out test set.
- [ ] Measure live ABBY accuracy, token usage and end-to-end latency under authorization.
- [ ] Validate target workstation concurrency, camera, crop and accessibility behavior.
- [ ] Obtain responsible quality personnel's approval of acceptance criteria and release.

Industrial automatic PASS remains unapproved until the outstanding gates are completed. See [production readiness](../Docs/PRODUCTION_READINESS.md).
