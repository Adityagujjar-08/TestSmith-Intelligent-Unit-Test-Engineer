"""Parsing, rendering and the validity filter (no LLM needed)."""
import ast

from testsmith.generator import (GeneratedTest, Suite, normalise, parse_naive, parse_structured,
                                 render, validity_filter)
from testsmith.llm import LLM, CacheMiss, store
from testsmith.subjects import Subject

import pytest

CODE = "def clamp(x, lo, hi):\n    if x < lo:\n        return lo\n    if x > hi:\n        return hi\n    return x\n"


@pytest.fixture
def subject():
    return Subject(id="adhoc", title="clamp", spec="Clamp x into [lo, hi].", source=CODE,
                   module_relpath="solution.py", import_line="from solution import clamp",
                   entry_point="clamp", mutants=[])


def test_parse_structured_with_fences():
    text = 'Sure!\n```json\n{"helpers": "", "tests": [{"name": "test_a", "category": "Boundary", ' \
           '"rationale": "r", "code": "def test_a():\\n    assert 1"}]}\n```'
    helpers, tests = parse_structured(text)
    assert helpers == "" and tests[0].category == "boundary" and tests[0].name == "test_a"


def test_parse_naive_splits_helpers_and_tests():
    text = "```python\nimport pytest\nX = 1\n\n@pytest.mark.slow\ndef test_one():\n    assert X\n\nclass TestGroup:\n    def test_two(self):\n        assert True\n```"
    helpers, tests = parse_naive(text)
    assert "X = 1" in helpers
    assert [t.name for t in tests] == ["test_one", "TestGroup"]
    assert tests[0].code.startswith("@pytest.mark.slow")


def test_normalise_renames_duplicates_and_drops_syntax_errors():
    tests = [GeneratedTest("test_a", "normal", "", "def test_a():\n    assert True"),
             GeneratedTest("test_a", "normal", "", "def test_a():\n    assert True"),
             GeneratedTest("test_b", "normal", "", "def test_b(:\n")]
    kept, dropped = normalise(tests)
    assert [t.name for t in kept] == ["test_a", "test_a_2"]
    assert "def test_a_2()" in kept[1].code
    assert dropped[0]["stage"] == "syntax"


def test_render_is_valid_python(subject):
    tests = [GeneratedTest("test_low", "boundary", "x below lo", "def test_low():\n    assert clamp(-1, 0, 5) == 0")]
    ast.parse(render(subject, tests, "", "structured"))


def test_validity_filter_drops_tests_failing_on_reference(subject):
    suite = Suite("structured", subject.id, [
        GeneratedTest("test_ok", "normal", "", "def test_ok():\n    assert clamp(3, 0, 5) == 3"),
        GeneratedTest("test_wrong", "normal", "", "def test_wrong():\n    assert clamp(9, 0, 5) == 9"),
    ], generated_count=2)
    validity_filter(subject, suite, backend="local")
    assert [t.name for t in suite.tests] == ["test_ok"]
    assert suite.dropped[0]["name"] == "test_wrong"


def test_replay_cache_roundtrip(tmp_path):
    store("hello", "world", model="m1", provider="manual", cache_dir=tmp_path)
    llm = LLM("replay", cache_dir=tmp_path)
    assert llm.complete("hello").text == "world"
    assert llm.usage()["cached_calls"] == 1
    with pytest.raises(CacheMiss):
        llm.complete("unknown prompt")
