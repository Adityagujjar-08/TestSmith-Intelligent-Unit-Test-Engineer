"""Human-written baseline tests for calculate_order_total.

These represent what a developer would typically write in ~30 minutes:
happy paths, the obvious thresholds and a few invalid inputs. They are the
comparison point for TestSmith's generated tests (proposal, section 7).
Expected values were derived by hand from the business rules in the
reference module's docstring.
"""
from decimal import Decimal

import pytest

from testsmith.targets.pricing import calculate_order_total

D = Decimal


def item(price, qty, sku="SKU"):
    return {"sku": sku, "unit_price": price, "quantity": qty}


# ---------------------------------------------------------------- normal cases
def test_single_domestic_item_pays_shipping():
    s = calculate_order_total([item("20.00", 2)])
    assert s.subtotal == D("40.00")
    assert s.discount == D("0.00")
    assert s.shipping == D("4.90")
    assert s.tax == D("8.53")          # (40.00 + 4.90) * 19 % = 8.531
    assert s.total == D("53.43")


def test_domestic_order_above_threshold_ships_free():
    s = calculate_order_total([item("30.00", 2)])
    assert s.shipping == D("0")
    assert s.total == D("71.40")


def test_gold_tier_discount_applies_after_bulk_discount():
    s = calculate_order_total([item("10.00", 10)], customer_tier="gold")
    # 100.00 - 5 % bulk = 95.00 ; - 10 % gold = 85.50
    assert s.discount == D("14.50")
    assert s.total == D("101.75")      # 85.50 + 0 shipping + 16.245 -> 16.25 VAT


def test_save10_coupon_applies_on_large_basket():
    s = calculate_order_total([item("60.00", 1)], coupon="SAVE10")
    assert s.discount == D("6.00")


def test_flat5_coupon():
    s = calculate_order_total([item("20.00", 1)], coupon="FLAT5")
    assert s.discount == D("5.00")


def test_france_uses_french_vat_and_eu_shipping():
    s = calculate_order_total([item("50.00", 1)], country="FR")
    assert s.shipping == D("9.90")
    assert s.tax == D("11.98")         # (50.00 + 9.90) * 20 %
    assert s.total == D("71.88")


def test_total_is_consistent_with_components():
    s = calculate_order_total([item("19.99", 3), item("4.50", 12)], "silver", "SAVE10", "NL")
    assert s.total == s.subtotal - s.discount + s.shipping + s.tax


# -------------------------------------------------------------- boundary cases
def test_free_shipping_at_exactly_50():
    s = calculate_order_total([item("25.00", 2)])
    assert s.shipping == D("0")


def test_bulk_discount_starts_at_10_items():
    s = calculate_order_total([item("10.00", 10)])
    assert s.discount == D("5.00")


def test_save10_not_applied_below_minimum_basket():
    s = calculate_order_total([item("40.00", 1)], coupon="SAVE10")
    assert s.discount == D("0.00")


# --------------------------------------------------------------- invalid input
def test_empty_order_rejected():
    with pytest.raises(ValueError):
        calculate_order_total([])


@pytest.mark.parametrize("qty", [0, 101])
def test_quantity_out_of_range_rejected(qty):
    with pytest.raises(ValueError):
        calculate_order_total([item("1.00", qty)])


def test_unknown_coupon_rejected():
    with pytest.raises(ValueError):
        calculate_order_total([item("10.00", 1)], coupon="FREEMONEY")


def test_unsupported_country_rejected():
    with pytest.raises(ValueError):
        calculate_order_total([item("10.00", 1)], country="US")
