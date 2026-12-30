from django.shortcuts import redirect, render


def home(request):
    """There is no public website: the front door is the dashboard (or the login page)."""
    return redirect("dashboard:home")


def error_403(request, exception=None):
    return render(request, "errors/403.html", status=403)


def error_404(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500(request):
    return render(request, "errors/500.html", status=500)
