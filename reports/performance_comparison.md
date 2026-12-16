# Before and after

The comparison uses the same 27 seeded synthetic scenarios, three per category. Timings are single runs on the local Windows workstation and are sensitive to scheduling. The baseline was recorded before changes. The optimized run is in [optimized_metrics.json](optimized_metrics.json). Baseline values are in [baseline_metrics.json](baseline_metrics.json).

| Metric | Baseline | Optimized | Difference | Sample and conditions |
| --- | --- | --- | --- | --- |
| Perception precision and recall | NOT MEASURED | 1.0 / 1.0 synthetic | No comparable baseline | 2 generated test images, 10 ferrules |
| Ferrule OCR exact match | NOT MEASURED | 0.90 synthetic | No comparable baseline | 10 readable labels, one deliberately changed prediction |
| Spatial correspondence | 0.994 | 0.994 | 0 | 27 synthetic comparisons |
| Defect precision | 1.000 | 1.000 | 0 | 11 predicted FAIL cases |
| Defect recall | 0.7333 | 0.7333 | 0 | 15 genuinely defective cases |
| False PASS rate | 0 / 15 | 0 / 15 | 0 | Genuinely defective cases |
| False FAIL rate | 0 / 6 | 0 / 6 | 0 | Genuinely correct cases |
| REVIEW rate | 0.3704 | 0.3704 | 0 | 27 synthetic comparisons |
| Average live API calls | NOT MEASURED | NOT MEASURED | — | Requires authorized gateway testing |
| Average input and output tokens | NOT MEASURED | NOT MEASURED | — | Provider reporting and authorization required |
| End-to-end inspection latency | NOT MEASURED | NOT MEASURED | — | Requires real workload and gateway |
| Comparison mean latency | 98.579 ms | 63.755 ms | −34.824 ms | 27 scenarios, one run each |
| Comparison P50 latency | 12.937 ms | 18.925 ms | +5.988 ms | 27 scenarios |
| Comparison P95 latency | 71.891 ms | 82.059 ms | +10.168 ms | 27 scenarios |
| Results page | NOT MEASURED | 64.81 / 88.39 / 208.81 ms | — | 100 / 1,000 / 10,000 pending records, three runs |
| History page | NOT MEASURED | 141.46 / 115.27 / 142.06 ms | — | Same isolated SQLite data |
| Peak memory | NOT MEASURED | 1,358,999 bytes | — | Maximum Python allocation peak in page tests |
| Automated tests | 327 passed, 3 skipped | 343 passed, 3 skipped | 16 additional passes | 8 subtests passed in both runs |

The comparison mean and percentiles moved in different directions. These runs do not establish a latency improvement. Four genuinely defective scenarios returned REVIEW. Missing-ferrule defect recall was 0 of 3, and extra-ferrule recall was 2 of 3. The one-sided 95% upper bound for zero false PASS observations among 15 defective cases is 0.181 under independence assumptions. These generated cases do not establish industrial performance.

## Image and database experiments

Image tests used a 2400 × 1600 synthetic text image, three warm runs per setting. Encoded byte counts were identical between runs. At the existing 2048 / quality 88 setting, the baseline median was 74.88 ms and the optimized median was 80.62 ms, with 139,755 bytes in both. Full measurements for 16 settings are in the JSON files. OCR quality was not measured across settings, so defaults remain unchanged.

The SQLite benchmark used pending synthetic inspections with metadata and no physical image files. It recorded 8 queries for results and 5 for history at each size. Populated result pages also verify report files, whose I/O cost remains unmeasured. Attempt allocation yielded 20, 60 and 100 unique allocations with 1, 3 and 5 threads respectively. Wall times were 332.10, 1141.06 and 2510.31 ms. This is a single-writer contention test and does not establish production submission capacity.

## Reproduce

```powershell
.\.venv\Scripts\python.exe -m validation.benchmark --suite comparison
.\.venv\Scripts\python.exe -m validation.benchmark --suite image
.\.venv\Scripts\python.exe -m validation.benchmark --suite database --sizes 100,1000,10000
```

Measure live performance only with authorized representative data and the procedure in the [validation SOP](../Docs/VALIDATION_SOP.md).
