"""Django job adapter for the shared PanelSight inspection engine."""
import io,json
from pathlib import Path
from PIL import Image,ImageDraw,ImageOps
from django.conf import settings
from django.core.files.base import ContentFile
from django.utils import timezone
from .models import Finding

def parse_roi(raw,width,height):
 try:
  data=json.loads(raw) if raw else None
  if data is None:return (0,0,width,height)
  if not isinstance(data,list) or len(data)!=4:raise ValueError()
  x1,y1,x2,y2=[int(round(float(v))) for v in data]
  if not (0<=x1<x2<=width and 0<=y1<y2<=height):raise ValueError()
  return (x1,y1,x2,y2)
 except (ValueError,TypeError,OverflowError):raise ValueError('ROI must contain four valid original-image pixel coordinates')

def run_inspection(ins):
    from pathlib import Path
    from django.conf import settings
    from django.core.files.base import ContentFile
    from django.db import transaction
    from django.utils import timezone
    from PIL import Image, ImageDraw, ImageOps
    from panelsight.config import load_settings
    from panelsight.domain.reference import GoldenReference as NativeReference
    from panelsight.inspection.engine import InspectionEngine

    from .archive import output_folder

    ins.reference_snapshot = ins.reference.reference_json
    try:
        config = load_settings(overrides={"output_dir": output_folder(ins) / "inspection" / "engine"})
        if config.simulated and not settings.DEBUG:
            raise ValueError("Mock inference is restricted to local development mode.")
        reference = NativeReference.model_validate(ins.reference_snapshot)
        if not reference.is_approved and config.vision_provider != "mock":
            raise ValueError("Live inspection requires an approved Golden Reference.")

        source = Path(ins.source_image.path)
        with Image.open(source) as source_image:
            image = ImageOps.exif_transpose(source_image).convert("RGB")
            width, height = image.size
        roi = ins.roi if isinstance(ins.roi, list) and len(ins.roi) == 4 else [0, 0, width, height]
        result = InspectionEngine(config).inspect(
            source, roi, reference,
            context={
                "operator_id": f"user-{ins.created_by_id or 0}",
                "project_id": f"project-{ins.project_id}",
                "panel_id": ins.project.panel_id or f"project-{ins.project_id}",
                "extraction_id": ins.uid,
                "device_hint": ins.reference.device_type,
            },
        )
        ins.raw_result = result.model_dump(mode="json")
        ins.verdict = result.verdict.value
        ins.provider = result.provider
        ins.provider_model = result.model
        ins.error = ""

        findings = []
        for check in result.checks:
            state = check.result if check.result in ("MATCH", "MISMATCH") else "REVIEW"
            boxes = [evidence.bbox_xyxy_px for evidence in check.evidence if evidence.bbox_xyxy_px]
            findings.append({
                "kind": check.check_type, "terminal": check.terminal_id or check.row_id or "",
                "expected": check.expected or "", "detected": check.detected or "", "state": state,
                "issue_code": ",".join(code.value for code in check.issue_codes)[:60],
                "bbox": boxes[0] if boxes else [],
                "priority": {"MISMATCH": 0, "REVIEW": 1, "MATCH": 3}[state], "detail": "",
            })
        for issue in result.issues:
            if issue.check_id and any(check.check_id == issue.check_id for check in result.checks):
                continue
            boxes = [evidence.bbox_xyxy_px for evidence in issue.evidence if evidence.bbox_xyxy_px]
            findings.append({
                "kind": "Issue", "terminal": "", "expected": "", "detected": "", "state": "REVIEW",
                "issue_code": issue.code.value, "bbox": boxes[0] if boxes else [], "priority": 1,
                "detail": issue.message[:280],
            })

        annotated = image.copy()
        draw = ImageDraw.Draw(annotated)
        for finding in findings:
            box = finding["bbox"]
            if box:
                draw.rectangle(tuple(box), outline="#D41E2A" if finding["state"] == "MISMATCH" else "#D18A00", width=3)
        with transaction.atomic():
            Finding.objects.bulk_create([Finding(inspection=ins, **item) for item in findings])
            ins.annotated_image.save(f"{ins.uid}.jpg", ContentFile(_jpeg(annotated)), save=False)
    except Exception as exc:
        ins.verdict = "ERROR"
        ins.error = f"{type(exc).__name__}: {exc}"[:750]
    ins.completed_at = timezone.now()
    ins.save()
    if ins.session_id:
        from .sessions import refresh_session_status
        refresh_session_status(ins.session)
    return ins

def _jpeg(im):
 buf=io.BytesIO();im.save(buf,'JPEG',quality=94);return buf.getvalue()
