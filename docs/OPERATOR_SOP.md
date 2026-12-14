# PanelSight operator SOP

1. Sign in. Create a project with a unique project code, name and optional panel ID.
2. In Reference Setup, choose the project, enter the device type (VMR, breaker, relay or custom) and device ID. Upload clear JPG, PNG or WEBP evidence images from useful views of the device.
3. Select **Generate Golden Reference** and wait for extraction to finish. In demo mode the page explicitly labels output as simulation.
4. Review each image and candidate box. Correct unreadable or incorrect OCR text and terminal markings. Add a review note or drawing reference.
5. Mark a ferrule-to-terminal link as confirmed only when the cable path and terminal are visibly unambiguous. Keep it unverified when obscured or uncertain. Save the draft as needed.
6. A staff administrator selects **Approve and Activate** only after checking every intended assignment against physical evidence and the approved engineering drawing. This creates a new immutable revision; old inspection snapshots remain tied to their original revision.
7. Choose the project and an approved device reference in Image Preparation & Inspect. Capture a clear image showing the device identity and required terminal area, then start the inspection.
8. Review FAIL and REVIEW findings first. Open their images and bounding boxes; resolve physical faults, unreadable labels and unverified relationships according to plant procedure. ERROR denotes a technical failure.
9. Open History to filter and inspect saved evidence. Export the inspection ZIP and JSON when needed.
10. For Abby/Gemini errors, verify `ABBY_API_KEY`, `ABBY_MODEL`, gateway connectivity and TLS first. Gemini uses its own `GEMINI_API_KEY` and `GEMINI_MODEL`. Fallback requires `ENABLE_PROVIDER_FALLBACK=true`, external processing approval and the Gemini authorization reference. HTTP 401/403 and invalid model/request settings need administrator correction and do not trigger fallback.

The portal supports image orientations and full-image discovery; manual ROI drawing, image rotation controls, automatic background jobs, and multi-image disagreement resolution still need product work before production deployment. The current Django inspection submission also runs synchronously. Keep this prototype out of safety-critical release decisions until plant qualification and live image validation are complete.
