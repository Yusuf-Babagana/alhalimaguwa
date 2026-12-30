from django.urls import path

from .views import admin, customers, finance, home, inventory, orders, products

app_name = "dashboard"
urlpatterns = [
    path("", home.home, name="home"),
    # Sales
    path("sales/", orders.order_list, name="orders"),
    path("sales/new/", orders.sale_add, name="sale_add"),
    path("sales/<str:reference>/", orders.order_detail, name="order_detail"),
    path("sales/<str:reference>/status/", orders.order_status, name="order_status"),
    path("sales/<str:reference>/edit/", orders.order_edit, name="order_edit"),
    path("sales/<str:reference>/print/", orders.order_print, name="order_print"),
    path("sales/<str:reference>/payment/", finance.payment_add, name="payment_add"),
    path("lookup/packs/", orders.pack_lookup, name="pack_lookup"),
    path("lookup/price/", orders.price_lookup, name="price_lookup"),
    # Customers
    path("customers/", customers.customer_list, name="customers"),
    path("customers/add/", customers.customer_form, name="customer_add"),
    path("customers/<int:pk>/", customers.customer_detail, name="customer_detail"),
    path("customers/<int:pk>/edit/", customers.customer_form, name="customer_edit"),
    path("customers/<int:pk>/statement/", customers.customer_statement, name="customer_statement"),
    path("customers/<int:pk>/price/", customers.price_save, name="price_save"),
    path("customer-prices/<int:pk>/delete/", customers.price_delete, name="price_delete"),
    # Items
    path("items/", products.product_list, name="products"),
    path("items/add/", products.product_form, name="product_add"),
    path("items/<int:pk>/", products.product_form, name="product_edit"),
    path("items/<int:pk>/delete/", products.product_delete, name="product_delete"),
    path("items/<int:pk>/toggle/", products.product_toggle, name="product_toggle"),
    path("items/<int:pk>/bulk/", products.bulk_add, name="bulk_add"),
    path("bulk/<int:pk>/delete/", products.bulk_delete, name="bulk_delete"),
    path("categories/", products.category_list, name="categories"),
    path("categories/add/", products.category_form, name="category_add"),
    path("categories/<int:pk>/", products.category_form, name="category_edit"),
    path("brands/", products.brand_list, name="brands"),
    path("brands/add/", products.brand_form, name="brand_add"),
    path("brands/<int:pk>/", products.brand_form, name="brand_edit"),
    path("groups/<str:kind>/<int:pk>/delete/", products.group_delete, name="group_delete"),
    # Stock
    path("stock/", inventory.stock_list, name="stock"),
    path("stock/<int:pk>/adjust/", inventory.stock_adjust, name="stock_adjust"),
    path("stock/movements/", inventory.movement_list, name="movements"),
    # Purchases and suppliers
    path("purchases/", inventory.purchase_list, name="purchases"),
    path("purchases/add/", inventory.purchase_add, name="purchase_add"),
    path("purchases/<int:pk>/", inventory.purchase_detail, name="purchase_detail"),
    path("purchases/<int:pk>/pay/", inventory.purchase_pay, name="purchase_pay"),
    path("supplier-payments/<int:pk>/delete/", inventory.supplier_payment_delete, name="supplier_payment_delete"),
    path("suppliers/", inventory.supplier_list, name="suppliers"),
    path("suppliers/add/", inventory.supplier_form, name="supplier_add"),
    path("suppliers/<int:pk>/", inventory.supplier_form, name="supplier_edit"),
    path("suppliers/<int:pk>/statement/", inventory.supplier_statement, name="supplier_statement"),
    # Money
    path("receipts/", finance.payment_list, name="payments"),
    path("receipts/<int:pk>/review/", finance.payment_review, name="payment_review"),
    path("expenses/", finance.expense_list, name="expenses"),
    path("expenses/add/", finance.expense_form, name="expense_add"),
    path("expenses/<int:pk>/", finance.expense_form, name="expense_edit"),
    path("expenses/<int:pk>/delete/", finance.expense_delete, name="expense_delete"),
    # Administration
    path("staff/", admin.staff_list, name="staff"),
    path("staff/add/", admin.staff_form, name="staff_add"),
    path("staff/<int:pk>/", admin.staff_form, name="staff_edit"),
    path("staff/<int:pk>/link/", admin.staff_link, name="staff_link"),
    path("activity/", admin.activity, name="activity"),
    path("settings/", admin.business_settings, name="settings"),
]
