from django.urls import path

from . import views

app_name = "payments"
urlpatterns = [
    path("evidence/<int:pk>/", views.evidence, name="evidence"),
    path("receipt/<str:number>/", views.receipt, name="receipt"),
]
