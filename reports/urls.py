from django.urls import path

from . import views

app_name = "reports"
urlpatterns = [
    path("", views.sales, name="sales"),
    path("products/", views.products, name="products"),
    path("stock/", views.stock, name="stock"),
    path("customers/", views.customers, name="customers"),
    path("outstanding/", views.outstanding, name="outstanding"),
    path("profit/", views.profit, name="profit"),
    path("payables/", views.payables, name="payables"),
    path("cash-book/", views.cash_book, name="cash_book"),
]
