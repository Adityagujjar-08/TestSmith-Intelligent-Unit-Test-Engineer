"""Reference implementation under test: order pricing for a small EU web shop.

This is the "real business logic" that TestSmith writes tests for. It is
deliberately rich in boundaries (thresholds, limits, rounding) and invalid-input
paths so that weak tests and strong tests can be told apart.

Business rules
--------------
1. Items: a non-empty list of mappings with ``unit_price`` and ``quantity``
   (``sku`` optional).
   * ``quantity`` must be an ``int`` (not ``bool``) between 1 and 100.
   * ``unit_price`` may be ``Decimal``, ``int``, ``float`` or numeric ``str``;
     it must be finite, >= 0 and have at most 2 decimal places.
2. Bulk discount: a line with quantity >= 10 gets 5 % off that line.
3. Loyalty tier (case-insensitive): standard 0 %, silver 5 %, gold 10 %,
   applied to the amount after bulk discount.
4. Coupon (case-insensitive, optional):
   * ``SAVE10`` - 10 % off, only if the amount after tier discount is >= 50.00.
   * ``FLAT5``  - 5.00 off, never taking the amount below 0.00.
   * any other code raises ``ValueError``.
5. Shipping, based on the discounted merchandise amount:
   * DE (domestic): 4.90, free from 50.00 (inclusive).
   * FR, NL, AT, IT, ES: 9.90, free from 100.00 (inclusive).
   * any other country raises ``ValueError``.
6. VAT of the destination country applies to merchandise + shipping.
7. Money is rounded to cents with ROUND_HALF_UP. The result always satisfies
   ``total == subtotal - discount + shipping + tax``.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Mapping, Sequence

CENT = Decimal("0.01")
ZERO = Decimal("0")

MAX_QUANTITY_PER_LINE = 100
BULK_THRESHOLD = 10
BULK_RATE = Decimal("0.05")

TIER_RATES = {
    "standard": Decimal("0.00"),
    "silver": Decimal("0.05"),
    "gold": Decimal("0.10"),
}

SAVE10_RATE = Decimal("0.10")
SAVE10_MIN_BASKET = Decimal("50.00")
FLAT_COUPON_AMOUNT = Decimal("5.00")

DOMESTIC_COUNTRY = "DE"
VAT_RATES = {
    "DE": Decimal("0.19"),
    "FR": Decimal("0.20"),
    "NL": Decimal("0.21"),
    "AT": Decimal("0.20"),
    "IT": Decimal("0.22"),
    "ES": Decimal("0.21"),
}
# (fee, free shipping from this merchandise amount, inclusive)
DOMESTIC_SHIPPING = (Decimal("4.90"), Decimal("50.00"))
EU_SHIPPING = (Decimal("9.90"), Decimal("100.00"))


@dataclass(frozen=True)
class OrderSummary:
    subtotal: Decimal   # sum of unit_price * quantity, before discounts
    discount: Decimal   # all discounts combined (bulk + tier + coupon)
    shipping: Decimal
    tax: Decimal
    total: Decimal


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _parse_price(raw: Any) -> Decimal:
    if isinstance(raw, bool):
        raise TypeError("unit_price must be a number, not bool")
    if isinstance(raw, float):
        raw = str(raw)
    if not isinstance(raw, (Decimal, int, str)):
        raise TypeError(f"unit_price has unsupported type {type(raw).__name__}")
    try:
        price = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"unit_price {raw!r} is not a number") from exc
    if not price.is_finite():
        raise ValueError("unit_price must be finite")
    if price < 0:
        raise ValueError("unit_price must not be negative")
    if price != price.quantize(CENT):
        raise ValueError("unit_price must have at most 2 decimal places")
    return price


def _parse_quantity(qty: Any) -> int:
    if isinstance(qty, bool) or not isinstance(qty, int):
        raise TypeError("quantity must be an int")
    if qty < 1 or qty > MAX_QUANTITY_PER_LINE:
        raise ValueError(f"quantity must be between 1 and {MAX_QUANTITY_PER_LINE}")
    return qty


def _validate_items(items: Any) -> list[tuple[Decimal, int]]:
    if not isinstance(items, (list, tuple)):
        raise TypeError("items must be a list or tuple")
    if len(items) == 0:
        raise ValueError("order must contain at least one item")
    lines = []
    for index, item in enumerate(items):
        if not isinstance(item, Mapping):
            raise TypeError(f"item {index} must be a mapping")
        if "unit_price" not in item or "quantity" not in item:
            raise ValueError(f"item {index} needs unit_price and quantity")
        lines.append((_parse_price(item["unit_price"]), _parse_quantity(item["quantity"])))
    return lines


def _normalise_tier(tier: Any) -> str:
    if not isinstance(tier, str):
        raise TypeError("customer_tier must be a string")
    key = tier.strip().lower()
    if key not in TIER_RATES:
        raise ValueError(f"unknown customer tier {tier!r}")
    return key


def _normalise_country(country: Any) -> str:
    if not isinstance(country, str):
        raise TypeError("country must be a string")
    code = country.strip().upper()
    if code not in VAT_RATES:
        raise ValueError(f"we do not ship to {country!r}")
    return code


def _coupon_discount(coupon: Any, amount: Decimal) -> Decimal:
    if coupon is None or coupon == "":
        return ZERO
    if not isinstance(coupon, str):
        raise TypeError("coupon must be a string or None")
    code = coupon.strip().upper()
    if code == "SAVE10":
        if amount < SAVE10_MIN_BASKET:
            return ZERO
        return amount * SAVE10_RATE
    if code == "FLAT5":
        return min(FLAT_COUPON_AMOUNT, amount)
    raise ValueError(f"unknown coupon {coupon!r}")


def _shipping_fee(country: str, merchandise: Decimal) -> Decimal:
    fee, free_from = DOMESTIC_SHIPPING if country == DOMESTIC_COUNTRY else EU_SHIPPING
    if merchandise >= free_from:
        return ZERO
    return fee


def calculate_order_total(
    items: Sequence[Mapping[str, Any]],
    customer_tier: str = "standard",
    coupon: str | None = None,
    country: str = "DE",
) -> OrderSummary:
    """Price an order: discounts, shipping and VAT, rounded to cents."""
    lines = _validate_items(items)
    tier = _normalise_tier(customer_tier)
    country = _normalise_country(country)

    subtotal = sum((price * qty for price, qty in lines), ZERO)
    bulk_discount = sum(
        (price * qty * BULK_RATE for price, qty in lines if qty >= BULK_THRESHOLD), ZERO
    )
    after_bulk = subtotal - bulk_discount
    tier_discount = after_bulk * TIER_RATES[tier]
    after_tier = after_bulk - tier_discount
    merchandise = after_tier - _coupon_discount(coupon, after_tier)

    subtotal_r = _money(subtotal)
    merchandise_r = _money(merchandise)
    shipping = _shipping_fee(country, merchandise_r)
    tax = _money((merchandise_r + shipping) * VAT_RATES[country])

    return OrderSummary(
        subtotal=subtotal_r,
        discount=subtotal_r - merchandise_r,
        shipping=shipping,
        tax=tax,
        total=merchandise_r + shipping + tax,
    )
