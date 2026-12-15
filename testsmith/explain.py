"""Explain test-suite results: why faults were caught or missed, and which tests matter.

Uses the classic Reach -> Infect -> Propagate view of mutation testing:

* **killed** - a valid test fails on the variant; we show which tests and the
  first failure message (assertion vs. exception vs. timeout).
* **not reached** - no test executes the mutated line on the reference
  (coverage gap): the fix is a new input that reaches that code.
* **reached, not detected** - tests run the faulty line but no assertion
  notices the different result (weak oracle), or the mutant may be equivalent.

Per test: *unique* tests are the only ones killing some fault (they matter
most), *redundant* tests kill only faults that others also kill, *weak* tests
kill nothing.
"""
from __future__ import annotations

import ast
import difflib


def changed_lines(reference: str, variant: str) -> list[int]:
    """1-based line numbers in ``reference`` that differ in ``variant``."""
    ref, var = reference.splitlines(), variant.splitlines()
    lines: list[int] = []
    for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(a=ref, b=var, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        lines.extend(range(i1 + 1, i2 + 1) if i2 > i1 else [i1 + 1 if i1 < len(ref) else i1])
    return sorted(set(lines))


def statement_lines(source: str, lines: list[int]) -> list[int]:
    """Map line numbers to the first line of the innermost enclosing statement.

    coverage.py reports a multi-line statement under its first line only, so a
    change on a continuation line must be looked up there.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return lines
    stmts = [n for n in ast.walk(tree) if isinstance(n, ast.stmt)]
    out = set()
    for line in lines:
        enclosing = [n for n in stmts if n.lineno <= line <= (n.end_lineno or n.lineno)]
        if not enclosing:
            out.add(line)
            continue
        inner = min(enclosing, key=lambda n: (n.end_lineno or n.lineno) - n.lineno)
        # compound statements (if/for/while/def) report their header line
        out.add(inner.lineno)
    return sorted(out)


def unified_diff(reference: str, variant: str, name: str = "variant") -> str:
    return "".join(difflib.unified_diff(
        reference.splitlines(keepends=True), variant.splitlines(keepends=True),
        fromfile="reference", tofile=name, n=1,
    ))


def _base(test_id: str) -> str:
    return test_id.split("[", 1)[0]


def explain_mutant(mutant: dict, reference_src: str, variant_src: str,
                   executed_lines: list[int], messages: dict[str, str]) -> dict:
    lines = changed_lines(reference_src, variant_src)
    reached = any(line in set(executed_lines) for line in statement_lines(reference_src, lines))
    if mutant["killed"]:
        if mutant.get("timed_out") and not mutant["killed_by"]:
            status, text = "killed", "The faulty version hung or burned CPU until the time limit."
        elif not mutant["killed_by"]:
            status, text = "killed", "The faulty version crashed before any test ran (e.g. at import)."
        else:
            first = mutant["killed_by"][0]
            msg = messages.get(first, "")
            how = "raised an unexpected exception" if (msg and "AssertionError" not in msg
                                                       and not msg.startswith("assert")) else "failed an assertion"
            text = (f"Detected by {len(mutant['killed_by'])} test(s); e.g. `{first}` {how}"
                    + (f": {msg}" if msg else "."))
            status = "killed"
    elif not reached:
        status = "not reached"
        text = (f"No test executes line(s) {', '.join(map(str, lines))} of the reference. "
                "Add an input that reaches this code path.")
    else:
        status = "reached, not detected"
        text = (f"Tests execute line(s) {', '.join(map(str, lines))}, but no test uses an input on "
                "which the faulty version behaves differently, or no assertion checks that difference "
                "(weak inputs or weak oracle; rarely, the mutant is equivalent).")
    return {"status": status, "changed_lines": lines, "explanation": text,
            "diff": unified_diff(reference_src, variant_src, mutant["variant"])}


def assess_tests(valid_tests: list[str], mutants: list[dict], metadata: dict | None = None) -> list[dict]:
    """One row per test function (parametrized cases are merged)."""
    killers: dict[str, set[str]] = {_base(t): set() for t in valid_tests}
    cases: dict[str, int] = {}
    for t in valid_tests:
        cases[_base(t)] = cases.get(_base(t), 0) + 1
    for m in mutants:
        for t in m["killed_by"]:
            killers.setdefault(_base(t), set()).add(m["variant"])
    kill_count: dict[str, int] = {}
    for kills in killers.values():
        for v in kills:
            kill_count[v] = kill_count.get(v, 0) + 1
    rows = []
    metadata = metadata or {}
    for test, kills in sorted(killers.items()):
        unique = sorted(v for v in kills if kill_count[v] == 1)
        if unique:
            verdict, why = "unique", f"only test that catches {', '.join(unique)}"
        elif kills:
            verdict, why = "redundant", "every fault it catches is also caught by another test"
        else:
            verdict, why = "weak", "catches none of the seeded faults"
        meta = metadata.get(test, {})
        rows.append({"test": test, "cases": cases.get(test, 1), "category": meta.get("category", "-"),
                     "rationale": meta.get("rationale", ""), "kills": sorted(kills),
                     "unique_kills": unique, "verdict": verdict, "why": why})
    return rows
