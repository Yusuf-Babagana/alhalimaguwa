from django.contrib import messages
from django.contrib.auth import views as auth
from django.contrib.auth.decorators import login_required
from django.contrib.messages.views import SuccessMessageMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy

from core.forms import StyledFormMixin
from core.utils import client_ip, log_activity, too_many

from .forms import LoginForm


class Login(auth.LoginView):
    template_name = "registration/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        email = request.POST.get("username", "").strip().lower()
        if too_many(f"login:{email}:{client_ip(request)}", 10, 900):
            messages.error(request, "Too many attempts. Wait 15 minutes, or reset your password.")
            return redirect("accounts:login")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        log_activity(self.request, "login", "Logged in")
        return response


@login_required
def after_login(request):
    return redirect("dashboard:home")


def _styled(form_class):
    return type(form_class.__name__, (StyledFormMixin, form_class), {})


class PasswordChange(SuccessMessageMixin, auth.PasswordChangeView):
    template_name = "registration/password_form.html"
    form_class = _styled(auth.PasswordChangeForm)
    success_url = reverse_lazy("accounts:after_login")
    success_message = "Password changed."
    extra_context = {"title": "Change your password", "button": "Change password"}


class PasswordReset(auth.PasswordResetView):
    template_name = "registration/password_form.html"
    form_class = _styled(auth.PasswordResetForm)
    email_template_name = "registration/reset_email.txt"
    subject_template_name = "registration/reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")
    extra_context = {
        "title": "Reset your password", "button": "Send reset link",
        "intro": "Enter the email address on your account and we will send you a link to set a new password.",
    }

    def form_valid(self, form):
        if too_many(f"reset:{client_ip(self.request)}", 8, 3600):
            return redirect(self.success_url)
        return super().form_valid(form)


class PasswordSet(SuccessMessageMixin, auth.PasswordResetConfirmView):
    template_name = "registration/password_form.html"
    form_class = _styled(auth.SetPasswordForm)
    success_message = "Password saved. You can log in now."
    extra_context = {"title": "Set your password", "button": "Save password"}
