# Phase 7 implementation report

1. **Initial repository** · Clean `main` at `e488cfd`. The local database contained no projects or inspection evidence. Its default evidence directory was absent.
2. **Baseline** · 327 passed, 3 skipped, 8 subtests passed. See [baseline metrics](baseline_metrics.json).
3. **Critical findings** · Reference submission failed on an import and local unauthenticated routes were unsuitable for network deployment.
4. **High-priority findings** · Incomplete responses, lost status edits, weak report binding and per-client ABBY limits could undermine reliability.
5. **Fixes** · Corrected submission, strengthened validation and evidence binding, made publication exclusive, and bounded web admission. The [audit](phase7_audit.md) records verification and residual risks.
6. **Preserved components** · The shared perception engine, ABBY gateway contract, deterministic comparison, existing workflows and historical evidence formats remain in place.
7. **New files** · See the [file inventory](file_inventory.md) for the complete list.
8. **Modified files** · The same inventory lists changes to existing files, including `.gitignore`.
9. **Perception** · Missing statuses and incomplete fields now preserve uncertainty. Uniform images are rejected before an API call.
10. **Comparison** · Added completeness guards and explicit false PASS and FAIL denominators. Thresholds remain provisional.
11. **Prompts** · Existing versioned prompts remain unchanged. No measured improvement is claimed.
12. **API and tokens** · Connection pooling and the existing request contract are preserved. Process admission and deadline handling were strengthened. Live usage remains unmeasured.
13. **Images** · Reused decoded RGB during preprocessing and measured 16 size and quality combinations. The existing image defaults remain unchanged.
14. **Latency** · Synthetic comparison mean decreased while P50 and P95 increased in single runs. No end-to-end improvement is established.
15. **Database** · Reduced repeated report parsing and query work, and improved SQLite attempt allocation. Synthetic page and contention results are in the performance report.
16. **Concurrency** · Web admission is bounded per process. Multiple processes need separate coordination.
17. **Security** · Added fail-closed production configuration, private evidence routes, structured redacted logs and deployment checks.
18. **Identity** · Production uses Django accounts and project-scoped administrator, associate and reviewer grants. Corporate SSO and MFA remain deployment decisions.
19. **Recovery** · Verified isolated backup and restore through management commands and synthetic tampering tests. A database-only snapshot preceded the additive local migration because the evidence directory and registered evidence were absent.
20. **Deployment** · Added a loopback Waitress server, health endpoints, production settings and a deployment guide. HSTS awaits approval.
21. **Automated tests** · 343 passed, 3 skipped, 8 subtests passed in the final run. The skips cover two opt-in live ABBY tests and a Windows symlink privilege test.
22. **Browser** · An isolated synthetic browser session covered project creation, crops, generation, correction, submission, review, filtering and history download.
23. **Benchmarks** · Synthetic comparisons, image preprocessing, SQLite pages up to 10,000 records and attempt allocation at 1, 3 and 5 threads ran. See [performance](performance_comparison.md).
24. **Unexecuted tests** · Live ABBY, physical camera, touch interactions, real TLS proxy and populated operational recovery were unavailable or lacked authorization.
25. **Limitations** · Missing-ferrule synthetic cases often return REVIEW. A temporary audit copy remained after Windows cleanup was blocked. See the [validation report](validation_report.md).
26. **Industrial validation** · Collect authorized ground truth, calibrate thresholds and evaluate held-out cases with quality personnel.
27. **ABB approvals** · Hosting, TLS, identity, secrets, data retention, access controls and operational recovery require organizational review.
28. **Release classification** · **PRODUCTION ACCEPTANCE PENDING**. Local software checks support continued controlled evaluation. Industrial acceptance and deployment approval remain open.
