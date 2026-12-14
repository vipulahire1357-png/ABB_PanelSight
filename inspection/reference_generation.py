"""Image-first Golden Reference discovery using PanelSight's shared pipeline."""
from pathlib import Path
import os

from panelsight.config import load_settings
from panelsight.domain.reference import GoldenReference
from panelsight.inspection.pipeline import InspectionPipeline


def generate_job_observations(job):
    """Run blind extraction. The placeholder expectations are empty and never enter OCR prompts."""
    settings = load_settings()
    if settings.app_mode == 'production':
        settings = settings.model_copy(update={'app_mode': 'development'})
    if not settings.simulated and os.getenv('PANEL_ALLOW_PROVIDER_UPLOAD','false').lower()!='true':
        raise PermissionError('Live provider uploads require PANEL_ALLOW_PROVIDER_UPLOAD=true after IT authorization.')
    placeholder = GoldenReference.model_validate({
        'schema_version': 'panelsight.reference.v1', 'reference_id': f'draft-{job.uid}', 'revision': 'draft',
        'approval': {'status': 'draft'},
        'device': {'device_type': job.device_type, 'device_id_label': 'UNVERIFIED'},
        'rows': [{'row_id': 'discovery', 'roi_type': 'upper_terminal_row', 'reading_order': 'left_to_right',
                  'terminal_identity_basis': 'none', 'required_checks': ['ferrule_label'],
                  'positions': [{'position': 1, 'terminal_id': None, 'expected_ferrule': ''}]}],
        'required_coverage': ['device', 'device_id', 'upper_terminal_row'],
    })
    paths = [Path(item.image.path) for item in job.images.all()]
    rois = []
    for ix in range(len(paths)):
        rois.append({'image_index': ix, 'roi_type': 'general', 'bbox': _image_bounds(paths[ix])})
    pipe = InspectionPipeline(settings)
    try:
        prep = pipe.prepare(paths, placeholder, operator_id=f'user-{job.created_by_id or 0}',
                            project_id=f'project-{job.project_id}', panel_id=f'project-{job.project_id}',
                            inspection_id=f'ref-{job.uid}', rois=rois)
        result = pipe.run(prep, export=False)
    finally:
        pass
    observations = {o.candidate_id: o for o in result.observations}
    imgs = {im.image_id: im for im in result.images}
    output = []
    for candidate in result.candidates:
        obs = observations.get(candidate.candidate_id)
        output.append({
            'id': candidate.candidate_id, 'image': imgs[candidate.image_id].file_name,
            'image_index': int(candidate.image_id.rsplit('_', 1)[-1]) - 1,
            'kind': candidate.kind, 'bbox_xyxy_px': candidate.bbox_xyxy_px,
            'text': (obs.detected_label or '') if obs else '',
            'terminal_id': (obs.terminal_label or '') if obs else '',
            'orientation': obs.orientation if obs else 'UNKNOWN',
            'status': obs.status if obs else 'UNREADABLE',
            'assignment_status': 'UNVERIFIED', 'evidence_class': 'observed',
            'confidence': None, 'uncertainty': obs.issue if obs else 'NO_OBSERVATION',
        })
    return {'observations': output, 'images': [{'image_id': im.image_id,'file_name':im.file_name,
            'width_px':im.width_px,'height_px':im.height_px,
            'quality':im.quality.model_dump(mode='json') if im.quality else None} for im in result.images],
            'provider': result.provider, 'model': result.model,
            'simulated': result.simulated, 'pipeline_version': result.app_version,
            'request_metrics': [m.model_dump(mode='json') for m in result.request_metrics],
            'warnings': result.verdict_reasons}


def _image_bounds(path):
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        return [0, 0, im.width, im.height]
