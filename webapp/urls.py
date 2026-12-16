from django.urls import path
from . import views
from . import inspection_views
from . import review_views
from . import history_views

app_name = "webapp"
urlpatterns = [
    path("", views.setup, name="setup"),
    path("projects/create/", views.project_create, name="project_create"),
    path("projects/<uuid:project_id>/archive/", views.project_archive, name="project_archive"),
    path("references/generate/", views.generate_reference, name="generate"),
    path("drafts/<uuid:draft_id>/correct/", views.correct_draft, name="correct"),
    path("drafts/<uuid:draft_id>/submit/", views.submit_reference, name="submit"),
    path("drafts/<uuid:draft_id>/image/<str:kind>/", views.draft_image, name="draft_image"),
    path("references/<uuid:reference_id>/", views.reference_detail, name="reference_detail"),
    path("references/<uuid:reference_id>/image/<str:kind>/", views.reference_image, name="reference_image"),
    path("inspect/", inspection_views.inspect_page, name="inspect"),
    path("projects/<uuid:project_id>/references/", inspection_views.project_references, name="project_references"),
    path("inspections/generate/", inspection_views.generate_inspection, name="inspection_generate"),
    path("inspection-drafts/<uuid:draft_id>/correct/", inspection_views.correct_inspection, name="inspection_correct"),
    path("inspection-drafts/<uuid:draft_id>/reanalyse/", inspection_views.reanalyse_inspection, name="inspection_reanalyse"),
    path("inspection-drafts/<uuid:draft_id>/discard/", inspection_views.discard_inspection, name="inspection_discard"),
    path("inspection-drafts/<uuid:draft_id>/submit/", inspection_views.submit_inspection, name="inspection_submit"),
    path("inspection-drafts/<uuid:draft_id>/image/<str:kind>/", inspection_views.inspection_draft_image, name="inspection_draft_image"),
    path("results/", review_views.results, name="inspection_results"),
    path("results/<uuid:inspection_id>/", review_views.inspection_review, name="inspection_review"),
    path("results/<uuid:inspection_id>/image/<str:role>/", review_views.inspection_review_image, name="inspection_review_image"),
    path("results/<uuid:inspection_id>/retry-comparison/", review_views.retry_comparison, name="inspection_retry"),
    path("history/", history_views.history_home, name="history"),
    path("history/projects/<uuid:project_id>/references/", history_views.history_references, name="history_references"),
    path("history/<uuid:project_id>/<uuid:reference_id>/", history_views.history_directory, name="history_directory"),
    path("history/<uuid:project_id>/<uuid:reference_id>/<str:folder>/", history_views.history_folder, name="history_folder"),
    path("history/<uuid:project_id>/<uuid:reference_id>/evidence/<str:kind>/<uuid:record_id>/<str:role>/<str:action>/",
         history_views.history_file, name="history_file"),
]
