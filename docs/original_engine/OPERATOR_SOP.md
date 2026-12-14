# Operator SOP - ABB PanelSight visual inspection

Scope: AI-assisted visual verification of devices, device IDs, ferrules, terminal assignment,
position and orientation against an approved Golden Reference.

**Visual inspection does not replace required electrical testing (continuity, insulation, functional
tests), plant quality procedures or safety procedures (LOTO, PPE, de-energised work).**

1. **Prepare the inspection.** Confirm the panel/project ID and that the assembly is in the state defined
   by the plant procedure. Start the local application with `manage.py runserver`. Check the header: mode must be PRODUCTION and the provider
   must not be mock for release inspections.
2. **Confirm the approved Golden Reference.** Tab 1 -> *Select reference*. Check reference ID, revision,
   device ID and `approval: APPROVED`. If it shows NOT APPROVED, stop and contact Quality.
3. **Capture clear panel images** using the approved plant procedure: perpendicular view, even lighting,
   no glare on ferrules, every ferrule label and terminal marking legible, whole rows in frame. Take extra
   close-ups for dense rows. Do not photograph unrelated confidential material.
4. **Import images.** Tab 1 -> *Add images*. Rejected files (wrong type, too large, corrupt) are listed.
5. **Select or verify ROIs.** Tab 2. Use *Auto-propose ROIs* or draw ROIs by left-dragging with the
   correct ROI type selected. Required: device, device ID, upper and lower terminal rows (as defined by the
   reference). Correct wrong proposals (*Apply type*, *Redraw*, *Delete*). Draw individual `ferrule` ROIs
   inside a row if ferrules are not detected automatically. Address image quality warnings.
6. **Preview numbered overlays.** *Preview Set-of-Mark*. Each ferrule must have exactly one box with a
   number; no box may sit on something that is not a ferrule; labels must not cover text.
7. **Execute.** Tab 3 -> *Start inspection*. Watch the progress. Use *Cancel* if wrong inputs were used.
8. **Review detected vs expected.** Tab 4: verdict banner, annotated image, check tables, issues.
   Select an issue to see its evidence crop.
9. **Interpret the verdict.**
   - PASS (green): all required checks matched. Release only if the banner does not say
     "not a release authorization".
   - FAIL (red): verified mismatch (wrong ferrule, swapped terminals, wrong device ID...). Do not release.
   - REVIEW (amber): evidence unreadable, missing, ambiguous or unverified. Not a pass.
   - ERROR (gray): technical failure (network, API, invalid AI response). Not a pass; rerun or escalate.
10. **Recapture or correct incomplete evidence.** For REVIEW caused by glare/blur/coverage, recapture and
    reinspect with a new inspection ID. Never edit images.
11. **Reinspect corrected assemblies.** After rework of a FAIL, run a new inspection. Earlier records stay.
12. **Record the authorized quality disposition.** Tab 4 -> *Human review*: reviewer ID, disposition
    (ACCEPT / REJECT / REWORK_AND_REINSPECT / RECAPTURE_REQUIRED) and reason. Only reviewers listed in
    `AUTHORIZED_REVIEWERS` are marked authorized. The automated result is never changed.
13. **Export and retain evidence.** *Export inspection ZIP* and archive it per the plant retention rule.

Escalate to Quality when: reference mismatch with documentation, repeated REVIEW on good images,
any doubt about safety or connectivity that the image cannot show.
