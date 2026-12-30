from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import staff_required
from core.utils import log_activity
from inventory.models import StockMovement
from inventory.services import move_stock
from products.models import Brand, BulkDiscount, Category, PriceAudit, Product, ProductVariant

from ..forms import BrandForm, BulkDiscountForm, CategoryForm, ProductForm, VariantFormSet
from .common import page_of, simple_form

PRICE_FIELDS = {"retail_price": "Retail price", "wholesale_price": "Wholesale price",
                "promo_price": "Special offer price", "purchase_price": "Purchase price"}


@staff_required("manage_products")
def product_list(request):
    products = Product.objects.select_related("category", "brand").prefetch_related("variants")
    search, category, state = request.GET.get("q", "").strip(), request.GET.get("category", ""), request.GET.get("state", "")
    if search:
        products = products.filter(Q(name__icontains=search) | Q(variants__sku__icontains=search)
                                   | Q(brand__name__icontains=search)).distinct()
    if category.isdigit():
        products = products.filter(category_id=category)
    if state in ("active", "hidden"):
        products = products.filter(is_active=state == "active")
    return render(request, "dashboard/products.html", {
        "page": page_of(request, products), "categories": Category.objects.all(), "search": search,
        "category": category, "state": state,
    })


@staff_required("manage_products")
def product_form(request, pk=None):
    product = get_object_or_404(Product, pk=pk) if pk else None
    show_cost = request.user.can("view_finance")
    form = ProductForm(request.POST or None, instance=product)
    packs = VariantFormSet(request.POST or None, instance=product or Product(), form_kwargs={"show_cost": show_cost},
                           queryset=ProductVariant.objects.order_by("unit", "size"))
    if request.method == "POST":
        if form.is_valid() and packs.is_valid():
            try:
                with transaction.atomic():
                    saved = form.save()
                    _save_packs(request, saved, packs)
                    log_activity(request, "product", f"{'Edited' if pk else 'Added'} item {saved}")
            except IntegrityError:
                form.add_error(None, "Two pack sizes are the same, or a stock code is already used.")
            else:
                messages.success(request, f"{saved.name} saved.")
                return redirect("dashboard:product_edit", pk=saved.pk)
        else:
            messages.error(request, "Some details need fixing. Look for the messages in red below.")
    context = {"form": form, "packs": packs, "product": product}
    if product:
        history = PriceAudit.objects.filter(variant__product=product).select_related("variant__product", "user", "order")
        if not show_cost:
            history = history.exclude(field="Purchase price")
        context.update(
            bulk_form=BulkDiscountForm(product=product), history=history[:10],
            bulk=BulkDiscount.objects.filter(variant__product=product).select_related("variant__product"),
        )
    return render(request, "dashboard/product_form.html", context)


def _save_packs(request, product, packs):
    packs.instance = product
    for form in packs.forms:
        data = form.cleaned_data
        if not data:
            continue
        variant = form.instance
        if data.get("DELETE"):
            if variant.pk:
                _remove_pack(request, variant)
            continue
        new = variant.pk is None
        variant.product = product
        changes = [] if new else [
            (label, form.initial.get(name), data[name]) for name, label in PRICE_FIELDS.items()
            if name in data and name in form.changed_data and form.initial.get(name) != data[name]
        ]
        form.save()
        for label, old, value in changes:
            PriceAudit.objects.create(variant=variant, field=label, old_value=old, new_value=value,
                                      reason="Edited on product page", user=request.user)
        if new and data.get("opening_stock"):
            move_stock(variant.pk, data["opening_stock"], StockMovement.Kind.OPENING, user=request.user)


def _remove_pack(request, variant):
    """Packs that appear on orders or purchases stay in the records and are only taken off sale."""
    label = variant.pack_label
    if variant.order_items.exists() or variant.purchase_items.exists():
        ProductVariant.objects.filter(pk=variant.pk).update(is_active=False)
        messages.info(request, f"{label} is on past sales or purchases, so it was marked not in use instead of deleted.")
    else:
        variant.delete()


@require_POST
@staff_required("manage_products")
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    name = product.name
    try:
        with transaction.atomic():
            product.delete()
        log_activity(request, "product", f"Deleted item {name}")
        messages.success(request, f"{name} deleted.")
    except ProtectedError:
        Product.objects.filter(pk=pk).update(is_active=False)
        log_activity(request, "product", f"Marked item {name} not in use")
        messages.info(request, f"{name} has past records, so it was marked not in use instead of deleted.")
    return redirect("dashboard:products")


@require_POST
@staff_required("manage_products")
def product_toggle(request, pk):
    product = get_object_or_404(Product, pk=pk)
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])
    state = "is in use again" if product.is_active else "is now marked not in use"
    log_activity(request, "product", f"{product} {state}")
    messages.success(request, f"{product.name} {state}.")
    return redirect("dashboard:products")


@require_POST
@staff_required("manage_products")
def bulk_add(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = BulkDiscountForm(request.POST, product=product)
    if form.is_valid():
        tier = form.save()
        log_activity(request, "price", f"Added bulk discount: {tier}")
        messages.success(request, "Bulk discount added.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect("dashboard:product_edit", pk=pk)


@require_POST
@staff_required("manage_products")
def bulk_delete(request, pk):
    tier = get_object_or_404(BulkDiscount.objects.select_related("variant__product"), pk=pk)
    log_activity(request, "price", f"Removed bulk discount: {tier}")
    tier.delete()
    messages.success(request, "Bulk discount removed.")
    return redirect("dashboard:product_edit", pk=tier.variant.product_id)


@staff_required("manage_products")
def category_list(request):
    return render(request, "dashboard/categories.html", {
        "items": Category.objects.annotate(total=Count("products")), "kind": "category"})


@staff_required("manage_products")
def brand_list(request):
    return render(request, "dashboard/categories.html", {
        "items": Brand.objects.annotate(total=Count("products")), "kind": "brand"})


def _group_form(request, pk, model, form_class, noun, back):
    obj = get_object_or_404(model, pk=pk) if pk else None
    return simple_form(request, form_class(request.POST or None, instance=obj),
                       title=f"Edit {obj}" if obj else f"Add a {noun}", back=back, noun=noun, action="product")


@staff_required("manage_products")
def category_form(request, pk=None):
    return _group_form(request, pk, Category, CategoryForm, "category", "dashboard:categories")


@staff_required("manage_products")
def brand_form(request, pk=None):
    return _group_form(request, pk, Brand, BrandForm, "brand", "dashboard:brands")


@require_POST
@staff_required("manage_products")
def group_delete(request, kind, pk):
    model, back = (Category, "dashboard:categories") if kind == "category" else (Brand, "dashboard:brands")
    obj = get_object_or_404(model, pk=pk)
    try:
        obj.delete()
        log_activity(request, "product", f"Deleted {kind} {obj}")
        messages.success(request, f"{obj} deleted.")
    except ProtectedError:
        messages.error(request, f"{obj} still has items. Move them first, or mark it not in use.")
    return redirect(back)
