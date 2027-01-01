"""Adds brands and common bakery items sold in Nigeria. Safe to run again: existing names are skipped.

No prices or stock: add a pack size with your own price to each item you sell.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from products.models import Brand, Category, Product

BRANDS = [
    "Golden Penny", "Honeywell", "Mama Gold", "Dangote", "BUA", "STK Royal", "Saf-Instant", "Blue Band", "Simas",
    "Topbake", "Devon King's", "Power Oil", "Peak", "Dano", "Three Crowns", "Foster Clark's", "Mr Chef",
]

ITEMS = {
    "Flour & Starch": ["Semolina", "Wheat Bran", "Whole Wheat Flour"],
    "Sugar": ["Icing Sugar", "Caster Sugar"],
    "Fats & Dairy": ["Vegetable Oil", "Shortening", "Whipping Cream Powder", "Eggs", "Evaporated Milk"],
    "Flavours & Colours": ["Butter Flavour", "Milk Flavour", "Strawberry Flavour", "Nutmeg", "Cinnamon Powder"],
    "Decorations": ["Coconut Flakes", "Raisins", "Fondant Icing"],
    "Improvers & Mixes": ["Bread Preservative", "Cake Emulsifier"],
    "Salt & Seasoning": ["Baking Salt"],
}


class Command(BaseCommand):
    help = "Add Nigerian brands and common bakery items, without prices or stock."

    @transaction.atomic
    def handle(self, *args, **options):
        brands = items = 0
        for name in BRANDS:
            if not Brand.objects.filter(name__iexact=name).exists():
                Brand.objects.create(name=name)
                brands += 1
        for category_name, names in ITEMS.items():
            category = (Category.objects.filter(name__iexact=category_name).first()
                        or Category.objects.create(name=category_name))
            for name in names:
                if not Product.objects.filter(name__iexact=name).exists():
                    Product.objects.create(name=name, category=category)
                    items += 1
        self.stdout.write(self.style.SUCCESS(f"{brands} brand(s) and {items} item(s) added."))
