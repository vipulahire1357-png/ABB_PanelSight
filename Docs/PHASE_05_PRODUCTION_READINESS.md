# Phase 5 production readiness

## Software and operations

- [x] Integrate signed wiring approval, v2 comparison, legacy routing and immutable revisions.
- [x] Validate migration 0012 on a disposable database and back up the local development database before migration.
- [x] Require administrator approval and protect absence requests with a durable claim.
- [x] Keep automatic absence verification disabled by default.
- [ ] Verify deployment authentication, TLS, secrets, explicit hosts and storage permissions on the pilot host.
- [ ] Rehearse full database and evidence backup and restore on a separate location.
- [ ] Confirm station capacity, database contention, request limits and operational monitoring.

## Qualification

- [ ] Freeze the approved model, code and configuration for each shadow run.
- [ ] Obtain independent ground truth and representative images for every applicable defect.
- [ ] Calibrate tolerances using at least five independently verified correct captures per reference.
- [ ] Measure false PASS, false FAIL, REVIEW, ERROR, per-defect recall, calls and latency with confidence intervals.
- [ ] Validate absence-verification precision before enabling it for routine use.
- [ ] Obtain written quality-owner and line-operations approval.

The proposed pilot exit targets are zero false PASS across at least 300 defective instances, at most 2% false FAIL, at most 10% unnecessary REVIEW, at most 1% ERROR, at most 1.3 ABBY calls per crop and p95 latency within 60 seconds. Production targets and sample sizes require quality-owner ratification. Zero false PASS across 3,000 independent defective instances gives an approximate one-sided 95% upper bound of 0.1%.

Software tests and synthetic results do not establish real-image accuracy or production acceptance. Keep manual release decisions in place until qualification is complete.
