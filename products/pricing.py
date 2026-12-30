"""The one place that decides what a customer pays.

Rule: the customer pays the LOWEST price they qualify for, out of
  1. Retail price, or the wholesale price if they are an approved wholesale customer
     and are buying at least the minimum wholesale quantity.
  2. The special offer price, while the offer is running.
  3. The price in (1) less a percentage: either the customer's own special discount or
     the bulk discount for this quantity, whichever is larger. The two are not added up.
  4. The price agreed with this customer, while it is valid.

Prices sent by a browser are never used. Every page and every order calls this module.
"""
from dataclasses import dataclass
from decimal import Decimal

from core.utils import to_money


@dataclass(frozen=True)
class Price:
    unit: Decimal
    list_price: Decimal
    rule: str

    @property
    def saving(self):
        return max(self.list_price - self.unit, Decimal("0"))


def get_price(variant, quantity=1, customer=None):
    wholesale = bool(customer and customer.is_wholesale)
    base, rule = variant.retail_price, "Retail price"
    if wholesale and variant.wholesale_price and quantity >= variant.min_wholesale_qty:
        base, rule = variant.wholesale_price, "Wholesale price"
    options = [(base, rule)]

    if variant.promo_active:
        options.append((variant.promo_price, "Special offer"))

    percent, percent_rule = Decimal("0"), ""
    if customer and customer.discount_percent:
        percent, percent_rule = customer.discount_percent, f"Customer discount {customer.discount_percent.normalize():f}%"
    group = "wholesale" if wholesale else "retail"
    for tier in variant.bulk_discounts.all():
        if quantity >= tier.min_quantity and tier.applies_to in ("all", group) and tier.percent > percent:
            percent, percent_rule = tier.percent, f"Bulk discount {tier.percent.normalize():f}%"
    if percent:
        options.append((to_money(base * (100 - percent) / 100), percent_rule))

    if customer and customer.pk:
        agreed = next((p for p in customer.custom_prices.all() if p.variant_id == variant.pk and p.is_current), None)
        if agreed:
            options.append((agreed.price, "Agreed price"))

    unit, rule = min(options, key=lambda option: option[0])
    return Price(unit=max(to_money(unit), Decimal("0")), list_price=variant.retail_price, rule=rule)
