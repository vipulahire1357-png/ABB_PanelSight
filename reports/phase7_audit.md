# Phase 7 application audit

The starting checkout was clean on `main` at `e488cfd4a7381a393d3dc08ce1961bd191f8e582`. The local database had 23 applied migrations, no projects, references, inspections, comparisons or drafts, and no users or groups. One session existed. The configured default evidence directory was absent. A verified database snapshot preceded the additive Phase 7 migration. No database reset or evidence deletion was performed.

The audit covered the perception pipeline, gateway adapter, deterministic comparison, Django views and permissions, storage, history, database transactions, configuration, tests, dependencies and tracked files. The operational database was read through a SQLite snapshot. The temporary copy was migrated for the audit. The result was zero registered files and zero issues with the evidence directory absent. This provides no assurance for an existing populated installation.

## P0 · Critical

| Finding | Reproduction and impact | Resolution and verification |
| --- | --- | --- |
| Golden Reference submission imported a function from the wrong module in `webapp/views.py`. | The submit path raised an import error after generating a draft. A reference could not be published. | Corrected the import, validated canonical image and perception identity, and added a claim before publication. Reference submission passed the new regression test and the synthetic browser workflow. |
| Development access was unauthenticated and unsuitable for network deployment. | The original settings and routes allowed project and evidence access without user identity. Exposure on a network could disclose industrial evidence or permit writes. | Added a separate fail-closed production configuration, login and project-scoped role checks, session and owner checks for drafts, and restricted administration. Production startup and authorization tests passed. Local development remains intentionally unauthenticated by default. |

## P1 · High

| Finding | Reproduction and impact | Resolution and verification |
| --- | --- | --- |
| Reference status edits were accepted but could be lost in the correction path. | Submit a status-only correction and inspect the saved draft and correction history. Unresolved evidence could be presented incorrectly. | Persist status changes and audit them with the revision. Regression and browser tests cover correction and submission. |
| Incomplete provider responses could look complete. | Omit statuses or row information, duplicate JSON keys, or omit unassigned observations. This could conceal uncertainty. | Reject duplicate and non-finite JSON, mark missing statuses ambiguous, propagate completeness flags and prevent incomplete reference use. Adversarial tests cover the cases. |
| A result without a valid registered report or with a cross-record pointer could appear as PASS. | Remove a report path or point an inspection at a different inspection's report. | Validate report identity, hashes and pointer binding in result summaries and detail views. Integrity tests exercise both cases. |
| File publication could overwrite a concurrent writer. | Two writers could pass the existence check before a replacing rename. | Publish a flushed temporary file with a non-replacing Windows rename or an exclusive POSIX hard link. A concurrent test verifies exactly one writer succeeds. Validate the operation on the deployment filesystem. |
| ABBY concurrency was scoped to individual clients. | Concurrent web requests created separate clients and could exceed the configured process limit. | Added process-wide web admission with a bounded wait and retained client-side request limits. The total deadline includes semaphore wait. Multi-process limits still require deployment coordination. |
| Draft and evidence access needed stronger binding. | A registered path or idempotency key could refer to an unintended draft or record. | Added session-directory containment, project and request identity checks, verified evidence streaming and production role checks. Tests cover cross-project and session access. |

## P2 · Medium

| Finding | Reproduction and impact | Resolution and verification |
| --- | --- | --- |
| SQLite attempt allocation read before acquiring a write lock. | Concurrent allocations could encounter lock contention or race. | Acquire the writer lock through an insert before incrementing the counter. Synthetic runs at 1, 3 and 5 threads produced unique numbers. SQLite remains a single-writer store. |
| Stale comparison claims without expiry could remain stuck. | A claim with a null expiry could not be reclaimed. | Permit reclaiming null-expiry claims through the existing claim mechanism. |
| Evidence and recovery lacked a whole-store verification command. | A missing file or orphan required manual investigation. | Added read-only evidence audits, manifest-hashed SQLite and evidence snapshots, and isolated restore. Tests detect tampering and preserve the original files. |
| Repeated image conversion and report parsing added work. | Preprocessing converted an already decoded image again. Review pages repeatedly parsed reports. | Reuse decoded RGB and bound compact report-header caching by content hash. Read and hash report files on each verification to detect changes with preserved timestamps. Benchmark results are recorded separately. |
| Production diagnostics and latency attribution were incomplete. | Stage durations and health were difficult to distinguish. | Added request IDs, structured logs, stage timing and local health endpoints. No gateway call is made by health checks. |

## P3 · Low

| Finding | Resolution |
| --- | --- |
| Baseline evaluation reported false PASS and FAIL against all cases. | Report rates against genuinely defective and correct cases, with counts and an upper bound when no false PASS is observed. |
| Local validation outputs and backup files needed stronger Git exclusions. | Extended `.gitignore`. The pre-existing tracked Phase 4 ZIP remains unchanged. |
| Deployment and validation instructions were incomplete. | Added production, security, backup and validation guides alongside reproducible commands. |

## Residual risks

No authorized industrial ground truth or live gateway access was used. Missing-ferrule scenarios frequently produced REVIEW instead of FAIL in the synthetic benchmark. Image quality thresholds remain provisional. SQLite concurrency, filesystem hard links, TLS termination, identity lifecycle and storage access controls require deployment validation. The tracked-file scan covers current tracked text and bounded ZIP contents, with no findings. It does not cover Git history or general entropy-based detection.
