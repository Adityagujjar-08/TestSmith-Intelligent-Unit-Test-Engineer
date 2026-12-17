"""Subjects: a function under test plus its ground-truth faulty variants.

A subject bundles everything the pipeline needs: the natural-language spec,
the reference source, how tests import it, the faulty variants (split into
public / hold-out) and, if available, human-written tests.

* ``pricing``      - the hand-written business function with 14 reviewed mutants.
* ``mbpp:<id>``    - an MBPP task with automatically generated AST mutants.
* ``adhoc``        - any function a user pastes into the dashboard.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Variant:
    id: str
    split: str          # public | holdout
    category: str
    description: str
    source: str


@dataclass
class Subject:
    id: str
    title: str
    spec: str                   # natural-language description given to the generator
    source: str                 # reference implementation
    module_relpath: str         # where the module lives inside the sandbox workspace
    import_line: str            # how tests import the function(s)
    entry_point: str
    mutants: list[Variant]
    human_tests: str | None = None
    support_files: dict[str, str] = field(default_factory=dict)

    def files_for(self, source: str) -> dict[str, str]:
        return {**self.support_files, self.module_relpath: source}

    def mutants_for(self, split: str = "all") -> list[Variant]:
        return [m for m in self.mutants if split == "all" or m.split == split]


def pricing_subject() -> Subject:
    from testsmith import mutants as seeded

    source = seeded.reference_source()
    doc = ast.get_docstring(ast.parse(source)) or ""
    spec = (
        "Function: calculate_order_total(items, customer_tier='standard', coupon=None, "
        "country='DE') -> OrderSummary(subtotal, discount, shipping, tax, total), "
        "all money values are decimal.Decimal.\n\n" + doc
    )
    variants = [
        Variant(m.id, m.split, m.category, m.description, seeded.apply_mutant(source, m))
        for m in seeded.MUTANTS
    ]
    human_path = ROOT / "tests" / "human" / "test_pricing_baseline.py"
    return Subject(
        id="pricing",
        title="EU web-shop order pricing (calculate_order_total)",
        spec=spec,
        source=source,
        module_relpath="testsmith/targets/pricing.py",
        import_line="from testsmith.targets.pricing import calculate_order_total, OrderSummary",
        entry_point="calculate_order_total",
        mutants=variants,
        human_tests=human_path.read_text(encoding="utf-8") if human_path.exists() else None,
        support_files={"testsmith/__init__.py": "", "testsmith/targets/__init__.py": ""},
    )


def build_ast_subject(subject_id: str, title: str, spec: str, code: str, entry_point: str,
                      human_tests: str | None = None, max_mutants: int = 12,
                      seed: int = 0) -> Subject:
    """Subject whose mutants are produced automatically by the AST mutator."""
    from testsmith.ast_mutator import generate_mutants

    reference = ast.unparse(ast.parse(code)) + "\n"   # normalised: diffs/line numbers line up
    variants = [
        Variant(m.id, m.split, m.category, m.description, m.source)
        for m in generate_mutants(reference, max_mutants=max_mutants, seed=seed)
    ]
    return Subject(
        id=subject_id, title=title, spec=spec, source=reference,
        module_relpath="solution.py", import_line=f"from solution import {entry_point}",
        entry_point=entry_point, mutants=variants, human_tests=human_tests,
    )


def get_subject(name: str, seed: int = 0, max_mutants: int = 12) -> Subject:
    if name == "pricing":
        return pricing_subject()
    if name.startswith("mbpp:"):
        from testsmith.mbpp import subject_for_task
        return subject_for_task(int(name.split(":", 1)[1]), seed=seed, max_mutants=max_mutants)
    raise ValueError(f"unknown subject {name!r} (use 'pricing' or 'mbpp:<task_id>')")
