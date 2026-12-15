from django.urls import path
from . import views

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
]
