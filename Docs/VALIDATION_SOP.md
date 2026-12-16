# Industrial validation procedure

## Collect and label

1. Obtain authorization for collection, storage, access and any ABBY processing. Store original images and labels in restricted storage outside Git.
2. Include representative device classes, correct assemblies, missing and extra ferrules, swaps, incorrect IDs, leading zeros, occlusion, glare, blur, perspective and multiple devices. Record panel and capture-session identities.
3. Have qualified quality personnel independently label the device, device ID, ferrules, physical rows, pixel boxes, exact text, visibility and assembly status. Resolve disagreements and retain the adjudication record. Preserve the original images.
4. Hash each image and build the manifest described in [validation](../validation/README.md). Keep each panel, session and duplicate image in one split. Reserve the test split until configuration is frozen.

## Evaluate

Run `python -m validation.evaluate validate --manifest <manifest>`. Evaluate saved predictions with `python -m validation.evaluate perception --manifest <manifest> --predictions <directory> --split test`. The default IoU threshold is 0.5. Record the threshold, software version and sample counts.

Build a labelled comparison manifest for every sample and run `python -m validation.comparison --manifest <comparison-manifest> --split test`. Use the calibration split to select thresholds and the validation split to check stability. Freeze the configuration and its digest before evaluating the held-out test split. Quality personnel must approve any production configuration.

Report detection precision, recall and F1, exact OCR across all readable labels, character error rate, row assignment, ordering and complete extraction. Inspect confident wrong OCR, missed objects and unresolved observations. For comparison, count false PASS among genuinely defective cases and false FAIL among genuinely correct cases. REVIEW and ERROR remain in the denominators. Report automatic coverage, defect precision and recall, and all confusion counts.

When zero false PASS cases are observed among `n` independent defective cases, the report gives the one-sided 95% upper bound `1 - 0.05^(1/n)`. Account for correlated panels and sessions when interpreting that bound. A zero count cannot establish zero risk.

## Measure cost and latency

With explicit authorization, run a bounded sample through the approved ABBY gateway. Record per-stage times, request counts, retries, provider-reported input and output tokens, cached and reasoning tokens when present, and usage coverage. Missing usage remains unavailable. Compare candidate prompts or image settings on the same labelled samples with equivalent conditions. Evaluate actual output tokens and accuracy before changing defaults.

Measure cold and warm end-to-end wall time and P50 and P95 across a representative workload. Include target workstation hardware, concurrency, image sizes and errors. Keep API calls disabled for comparison, review and history. Review false PASS cases individually and retain all evidence. Obtain signed quality and IT acceptance before industrial release.
