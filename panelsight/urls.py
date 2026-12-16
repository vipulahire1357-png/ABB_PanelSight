from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from . import health

urlpatterns = [
    path("accounts/login/", auth_views.LoginView.as_view(template_name="webapp/login.html"), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("health/live/", health.live, name="health_live"),
    path("health/ready/", health.ready, name="health_ready"),
    path("admin/", admin.site.urls),
    path("", include("webapp.urls")),
]
