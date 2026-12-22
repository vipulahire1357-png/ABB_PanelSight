from django.urls import path
from . import views
from . import inspection_views
from . import review_views
from . import history_views
from . import panel_views
from . import advanced_views

app_name = "webapp"
urlpatterns = [
    path("", views.setup, name="setup"),
    path("validation/advanced/", advanced_views.advanced_preview, name="advanced_preview"),
    path("projects/create/", views.project_create, name="project_create"),
    path("projects/<uuid:project_id>/archive/", views.project_archive, name="project_archive"),
    path("projects/<uuid:project_id>/setup-references/", views.setup_references, name="setup_references"),
    path("references/generate/", views.generate_reference, name="generate"),
    path("drafts/<uuid:draft_id>/correct/", views.correct_draft, name="correct"),
    path("drafts/<uuid:draft_id>/submit/", views.submit_reference, name="submit"),
    path("drafts/<uuid:draft_id>/image/<str:kind>/", views.draft_image, name="draft_image"),
    path("references/<uuid:reference_id>/", views.reference_detail, name="reference_detail"),
    path("references/<uuid:reference_id>/image/<str:kind>/", views.reference_image, name="reference_image"),
    path("results/<uuid:inspection_id>/attest-absence/", review_views.retired_absence_review, name="attest_absence"),
    path("inspect/", panel_views.inspect_page, name="inspect"),
    path("projects/<uuid:project_id>/panel-references/", panel_views.panel_references, name="panel_references"),
    path("panels/prepare/", panel_views.prepare, name="panel_prepare"),
    path("panels/pending/<uuid:draft_id>/remove/", panel_views.remove, name="panel_remove"),
    path("projects/<uuid:project_id>/panels/start/", panel_views.start, name="panel_start"),
    path("panels/queue/", panel_views.queue, name="panel_queue"),
    path("panels/devices/<uuid:draft_id>/retry/", panel_views.retry, name="panel_retry"),
    path("panels/devices/<uuid:draft_id>/output/", panel_views.device_output, name="panel_device_output"),
    path("panels/devices/<uuid:draft_id>/thumbnail/", panel_views.thumbnail, name="panel_thumbnail"),
    path("panels/<uuid:batch_id>/submit/", panel_views.submit, name="panel_submit"),
    path("panels/<uuid:batch_id>/resume/", panel_views.resume, name="panel_resume"),
    path("projects/<uuid:project_id>/references/", inspection_views.project_references, name="project_references"),
    path("inspections/generate/", inspection_views.generate_inspection, name="inspection_generate"),
    path("inspection-drafts/<uuid:draft_id>/correct/", inspection_views.correct_inspection, name="inspection_correct"),
    path("inspection-drafts/<uuid:draft_id>/reanalyse/", inspection_views.reanalyse_inspection, name="inspection_reanalyse"),
    path("inspection-drafts/<uuid:draft_id>/discard/", inspection_views.discard_inspection, name="inspection_discard"),
    path("inspection-drafts/<uuid:draft_id>/submit/", inspection_views.submit_inspection, name="inspection_submit"),
    path("inspection-drafts/<uuid:draft_id>/image/<str:kind>/", inspection_views.inspection_draft_image, name="inspection_draft_image"),
    path("results/", review_views.results, name="inspection_results"),
    path("projects/<uuid:project_id>/result-options/", review_views.result_options, name="result_options"),
    path("results/<uuid:inspection_id>/", review_views.inspection_review, name="inspection_review"),
    path("results/<uuid:inspection_id>/image/<str:role>/", review_views.inspection_review_image, name="inspection_review_image"),
    path("results/<uuid:inspection_id>/retry-comparison/", review_views.retry_comparison, name="inspection_retry"),
    path("history/", history_views.history_home, name="history"),
    path("history/projects/<uuid:project_id>/references/", history_views.history_references, name="history_references"),
    path("history/<uuid:project_id>/<uuid:reference_id>/", history_views.history_directory, name="history_directory"),
    path("history/<uuid:project_id>/<uuid:reference_id>/attempt/<uuid:inspection_id>/", history_views.history_attempt, name="history_attempt"),
    path("history/<uuid:project_id>/<uuid:reference_id>/<str:folder>/", history_views.history_folder, name="history_folder"),
    path("history/<uuid:project_id>/<uuid:reference_id>/evidence/<str:kind>/<uuid:record_id>/<str:role>/<str:action>/",
         history_views.history_file, name="history_file"),
]
