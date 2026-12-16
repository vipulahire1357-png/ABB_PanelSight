# Production readiness

**Classification · PRODUCTION ACCEPTANCE PENDING**

The local implementation passes its automated regression suite and synthetic browser workflow. Production settings, a loopback WSGI startup and isolated backup and restore are exercised. The industrial accuracy and organizational approvals remain open.

| Gate | Status | Evidence and remaining work |
| --- | --- | --- |
| A · Software correctness | Local checks passed | 343 tests passed, 3 skipped and 8 subtests passed. Migrations are consistent. |
| B · Evidence integrity | Conditional | Synthetic integrity, tampering and restore tests passed. The local operational snapshot contained no evidence and its evidence directory was absent. Audit populated storage and validate backup recovery before deployment. |
| C · Security | Local checks passed | Production requires a secret and authentication, and project-scoped roles protect evidence. Configure approved TLS, proxy, account lifecycle and filesystem access. Django reports HSTS warning W004 pending topology approval. |
| D · Industrial accuracy | Pending | Representative authorized ground truth, calibrated thresholds, held-out false PASS and FAIL rates, and quality approval are outstanding. |
| E · Performance | Partial | Synthetic image, comparison and SQLite page benchmarks ran. Live end-to-end latency, provider tokens and target workstation load remain unmeasured. |
| F · Deployment | Partial | Loopback production startup and health checks passed. ABB IT and information-security approvals, managed secrets, deployment topology and operational recovery exercises remain open. |

Do not use automatic PASS for industrial release until responsible quality personnel approve the held-out validation and acceptance criteria. Limit current use to controlled engineering evaluation with human review. Preserve all evidence and record any discrepancies.

See [validation SOP](VALIDATION_SOP.md), [deployment guide](DEPLOYMENT_GUIDE.md), [security review](SECURITY_REVIEW.md) and [backup guide](BACKUP_AND_RECOVERY.md).
