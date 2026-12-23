"""Django sign-in with role validation and shared throttling."""
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.shortcuts import render
from django.urls import reverse

from .access import ADMIN, role_for
from . import login_throttle


class PanelAuthenticationForm(AuthenticationForm):
    error_messages = {"invalid_login": "Invalid username or password.", "inactive": "Invalid username or password."}

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not role_for(user):
            raise self.get_invalid_login_error()


class PanelLoginView(LoginView):
    template_name = "webapp/login.html"
    authentication_form = PanelAuthenticationForm

    def post(self, request, *args, **kwargs):
        self.username = request.POST.get("username", "")[:254]
        self.address = request.META.get("REMOTE_ADDR", "")
        delay = login_throttle.retry_after(self.username, self.address)
        if delay:
            return self.throttled(delay)
        return super().post(request, *args, **kwargs)

    def throttled(self, delay):
        response = render(self.request, self.template_name, {
            "form": self.get_form(),
            "throttle_error": "Too many unsuccessful attempts. Please try again later.",
        }, status=429)
        response["Retry-After"] = str(delay)
        return response

    def form_invalid(self, form):
        delay = login_throttle.record_failure(self.username, self.address)
        if delay:
            return self.throttled(delay)
        return super().form_invalid(form)

    def form_valid(self, form):
        login_throttle.clear_user(form.get_user().get_username())
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("webapp:setup" if role_for(self.request.user) == ADMIN else "webapp:inspect")
