from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.templatetags.static import static
from django.views.generic import RedirectView
from . import health
from webapp.auth_views import PanelLoginView

urlpatterns = [
    path("favicon.ico", RedirectView.as_view(url=static("webapp/images/abb-logo.svg"), permanent=True)),
    path("accounts/login/", PanelLoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("health/live/", health.live, name="health_live"),
    path("health/ready/", health.ready, name="health_ready"),
    path("", include("webapp.urls")),
]
