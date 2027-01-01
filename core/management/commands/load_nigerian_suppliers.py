"""Adds well-known Nigerian suppliers of bakery ingredients. Safe to run again: existing names are skipped.

Addresses and contacts were collected from public listings in January 2027 and have not been confirmed
with the companies, so each record says to check them before ordering or paying.
"""
from django.core.management.base import BaseCommand

from inventory.models import Supplier

CHECK = "Details from public listings (January 2027). Confirm by phone or on the company's website before paying."

SUPPLIERS = [
    {"name": "Flour Mills of Nigeria Plc (Golden Penny)", "phone": "+234 705 689 1000",
     "address": "1 Golden Penny Place, Wharf Road, Apapa, Lagos, Nigeria",
     "notes": "Flour. Website: fmnplc.com"},
    {"name": "Dangote Sugar Refinery Plc",
     "address": "3rd Floor, GDNL Building, Terminal E, Shed 20, NPA Wharf Port Complex, Apapa, Lagos, Nigeria",
     "notes": "Sugar. Website: sugar.dangote.com"},
    {"name": "BUA Foods Plc", "email": "info@buafoodsplc.com",
     "address": "3rd Floor, BUA Towers, PC 32 Churchgate Street, Victoria Island, Lagos, Nigeria",
     "notes": "Flour and sugar. Website: buafoodsplc.com"},
    {"name": "Crown Flour Mills (Olam Agri)", "email": "nigeria-enquiries@olamagri.com",
     "address": "20 North Avenue, Apapa, Lagos, Nigeria",
     "notes": "Flour. A Kaduna mill is also listed: 15 Somalia Road, Barnawa, Kaduna."},
    {"name": "Nutrichem Nigeria", "address": "Lagos, Nigeria",
     "notes": "Margarine, shortening and whip cream. Website: nutrichem.com.ng"},
    {"name": "Bakery Technologies Ltd (Topbake)", "address": "Nigeria",
     "notes": "Bakery ingredients, including Topbake margarine. Website: bakerytechlimited.com"},
    {"name": "STK Industries Limited", "address": "Nigeria",
     "notes": "Instant dry yeast and margarine. Website: stkindustries.com"},
]


class Command(BaseCommand):
    help = "Add Nigerian bakery ingredient suppliers."

    def handle(self, *args, **options):
        added = 0
        for details in SUPPLIERS:
            if Supplier.objects.filter(name__iexact=details["name"]).exists():
                self.stdout.write(f"Already there: {details['name']}")
                continue
            supplier = Supplier(**{**details, "notes": f"{details['notes']}\n{CHECK}"})
            supplier.full_clean()
            supplier.save()
            added += 1
            self.stdout.write(f"Added: {supplier.name}")
        self.stdout.write(self.style.SUCCESS(f"{added} supplier(s) added."))
