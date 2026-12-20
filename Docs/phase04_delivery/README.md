# ABB PanelSight — Phase 4 delivery: hierarchical deterministic comparison

Contents:

| Path | Description |
| --- | --- |
| `repository/` | Files to copy to the repository root (repository-relative paths) |
| `repository/hierarchical_comparison/` | Phase 4 package and its README |
| `repository/tests/hierarchical_comparison/` | 54 offline tests |
| `repository/Docs/hierarchical_comparison_config.example.json` | Default configuration |
| `examples/practical_example/` | Synthetic outputs of the specification example (JSON and annotations) |
| `INTEGRATION_GUIDE.md` | Placement, consumed interfaces, routing, evidence, persistence, tests, rollback |
| `PHASE_04_IMPLEMENTATION_REPORT.md` | Audit, algorithms, decision rules, test results, limitations |

Do not copy this `README.md` over the repository README. The package documentation is
`repository/hierarchical_comparison/README.md`.

Quick start after copying:

```powershell
$env:PANELSIGHT_LIVE_TESTS = "0"
.\.venv\Scripts\python.exe -m pytest -q tests/hierarchical_comparison
.\.venv\Scripts\python.exe -m hierarchical_comparison.examples
```

The example prints:

```
FAIL: 1 confirmed defect(s): SWAPPED_FERRULES; review also required: SUSPECTED_MISSING_FERRULE
FAIL: 2 confirmed defect(s): MISSING_FERRULE, SWAPPED_FERRULES
```

The first line is the comparison without absence evidence, the second with an administrator
attestation for terminal `REF-D02-U02`. No ABBY or Gemini request is made. The delivery contains no
API keys, databases, caches or production inspection data.
