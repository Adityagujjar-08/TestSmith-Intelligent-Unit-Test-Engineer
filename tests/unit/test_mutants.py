"""Ground-truth sanity: every seeded mutant applies cleanly and is a real change."""
import ast

import pytest

from testsmith.mutants import MUTANTS, apply_mutant, reference_source, select


@pytest.mark.parametrize("mutant", MUTANTS, ids=lambda m: m.id)
def test_mutant_applies_once_and_compiles(mutant):
    source = apply_mutant(reference_source(), mutant)
    assert source != reference_source()
    ast.parse(source)


def test_ids_unique_and_splits_balanced():
    assert len({m.id for m in MUTANTS}) == len(MUTANTS)
    assert len(select("public")) == len(select("holdout")) == 7


def test_unknown_split_rejected():
    with pytest.raises(ValueError):
        select("secret")
