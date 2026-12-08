"""Seeded faulty variants ("mutants") of the reference pricing function.

Each mutant is a small, realistic bug expressed as exact text replacements on
the reference source. Keeping mutants as patches (instead of 14 hand-copied
files) guarantees every variant differs from the reference in exactly one
idea, and makes the ground truth easy to review.

Splits
------
* ``public``  - may be shown to developers and, later, used while tuning the
  LLM prompt.
* ``holdout`` - never shown to the generator or used for prompt tuning. The
  final fault-detection rate is reported on this split (proposal, section 8).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

REFERENCE_PATH = Path(__file__).parent / "targets" / "pricing.py"


@dataclass(frozen=True)
class Mutant:
    id: str
    split: str                                  # "public" | "holdout"
    category: str                               # boundary | logic | validation | rounding
    description: str
    replacements: tuple[tuple[str, str], ...]   # (old, new) exact text


MUTANTS: tuple[Mutant, ...] = (
    # ---------------------------------------------------------------- public
    Mutant("M01", "public", "boundary",
           "Bulk discount starts at 11 items instead of 10 (off-by-one).",
           (("if qty >= BULK_THRESHOLD", "if qty > BULK_THRESHOLD"),)),
    Mutant("M02", "public", "boundary",
           "Free-shipping threshold is exclusive (exactly 50.00 still pays).",
           (("if merchandise >= free_from:", "if merchandise > free_from:"),)),
    Mutant("M03", "public", "logic",
           "German VAT is charged for every destination country.",
           (("* VAT_RATES[country])", "* VAT_RATES[DOMESTIC_COUNTRY])"),)),
    Mutant("M04", "public", "logic",
           "SAVE10 ignores its 50.00 minimum basket.",
           (("if amount < SAVE10_MIN_BASKET:", "if amount < ZERO:"),)),
    Mutant("M05", "public", "validation",
           "Quantity upper limit is 1000 instead of 100.",
           (("qty > MAX_QUANTITY_PER_LINE:", "qty > MAX_QUANTITY_PER_LINE * 10:"),)),
    Mutant("M06", "public", "logic",
           "Tier discount is computed on the subtotal before bulk discount.",
           (("tier_discount = after_bulk * TIER_RATES[tier]",
             "tier_discount = subtotal * TIER_RATES[tier]"),)),
    Mutant("M07", "public", "logic",
           "EU orders use domestic shipping fee and threshold.",
           (("DOMESTIC_SHIPPING if country == DOMESTIC_COUNTRY else EU_SHIPPING",
             "DOMESTIC_SHIPPING"),)),
    # --------------------------------------------------------------- holdout
    Mutant("H01", "holdout", "rounding",
           "Banker's rounding (ROUND_HALF_EVEN) instead of ROUND_HALF_UP.",
           (("from decimal import ROUND_HALF_UP,", "from decimal import ROUND_HALF_EVEN,"),
            ("rounding=ROUND_HALF_UP)", "rounding=ROUND_HALF_EVEN)"))),
    Mutant("H02", "holdout", "boundary",
           "FLAT5 can push the merchandise amount below zero.",
           (("return min(FLAT_COUPON_AMOUNT, amount)", "return FLAT_COUPON_AMOUNT"),)),
    Mutant("H03", "holdout", "validation",
           "Negative-price guard uses the wrong bound (accepts -100 < price < 0).",
           (("if price < 0:", "if price < -100:"),)),
    Mutant("H04", "holdout", "validation",
           "bool is accepted as a quantity (True == 1).",
           (("if isinstance(qty, bool) or not isinstance(qty, int):",
             "if not isinstance(qty, int):"),)),
    Mutant("H05", "holdout", "logic",
           "VAT is not charged on shipping.",
           (("_money((merchandise_r + shipping) * ", "_money(merchandise_r * "),)),
    Mutant("H06", "holdout", "validation",
           "Coupon codes are case-sensitive ('save10' is rejected).",
           (("code = coupon.strip().upper()", "code = coupon.strip()"),)),
    Mutant("H07", "holdout", "validation",
           "Customer tier is case-sensitive ('Gold' is rejected).",
           (("key = tier.strip().lower()", "key = tier.strip()"),)),
)


def reference_source() -> str:
    return REFERENCE_PATH.read_text(encoding="utf-8")


def apply_mutant(source: str, mutant: Mutant) -> str:
    """Return the mutated source; fail loudly if a patch no longer matches."""
    for old, new in mutant.replacements:
        count = source.count(old)
        if count != 1:
            raise ValueError(
                f"{mutant.id}: expected exactly one match for {old!r}, found {count}"
            )
        source = source.replace(old, new)
    return source


def select(split: str = "all") -> list[Mutant]:
    if split == "all":
        return list(MUTANTS)
    chosen = [m for m in MUTANTS if m.split == split]
    if not chosen:
        raise ValueError(f"unknown split {split!r}; use public, holdout or all")
    return chosen
