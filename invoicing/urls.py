from django.urls import path

from . import views

app_name = "invoicing"
urlpatterns = [
    path("<str:reference>/", views.invoice, name="invoice"),
    path("<str:reference>/pdf/", views.invoice_pdf, name="pdf"),
]
