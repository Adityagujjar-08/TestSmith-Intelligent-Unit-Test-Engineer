from pathlib import Path
from testsmith.ast_mutator import generate_mutants, normalize_source


def test_normalize_and_generate_mutants_pricing():
    src = Path("testsmith/targets/pricing.py").read_text(encoding="utf-8")
    norm = normalize_source(src)
    assert norm.endswith("\n")

    mset = generate_mutants(src, seed=0)
    assert len(mset.mutants) > 0
    mutant_sources = {m.source for m in mset.mutants}
    assert norm not in mutant_sources
    assert len(mutant_sources) == len(mset.mutants)

    splits = {m.split for m in mset.mutants}
    assert splits <= {"public", "holdout"}
    public_count = sum(1 for m in mset.mutants if m.split == "public")
    holdout_count = sum(1 for m in mset.mutants if m.split == "holdout")
    assert abs(public_count - holdout_count) <= 1


def test_docstrings_are_not_mutated():
    code = '''
def add(a, b):
    """Add two numbers."""
    return a + b
'''
    mset = generate_mutants(code, seed=42)
    for m in mset.mutants:
        assert "Add two numbers." in m.source
