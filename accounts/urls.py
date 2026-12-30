from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy

from . import views

app_name = "accounts"
urlpatterns = [
    path("login/", views.Login.as_view(), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("welcome/", views.after_login, name="after_login"),
    path("password/change/", views.PasswordChange.as_view(), name="password_change"),
    path("password/reset/", views.PasswordReset.as_view(), name="password_reset"),
    path("password/reset/sent/", auth.PasswordResetDoneView.as_view(template_name="registration/reset_sent.html"),
         name="password_reset_done"),
    path("password/set/<uidb64>/<token>/", views.PasswordSet.as_view(success_url=reverse_lazy("accounts:login")),
         name="password_reset_confirm"),
]
