"""LLM test generation: prompts, parsing, rendering, validity filter, feedback loop.

Suites produced here
--------------------
``naive``       one plain prompt ("write pytest tests"), output used as-is.
``structured``  TestSmith prompt: tests tagged normal / boundary / invalid with a
                rationale, then the *validity filter* drops every test that fails
                on the reference (a test that fails on correct code is wrong).
``testsmith``   structured + one *feedback round*: tests are run on the PUBLIC
                faulty variants only; surviving public faults are described to
                the LLM, which writes extra tests. Hold-out variants are never
                shown, so hold-out scores measure generalisation, not overfitting.

CLI
---
    python -m testsmith.generator --subject pricing --style testsmith --provider anthropic
    python -m testsmith.generator --subject pricing --style structured --dump-prompt
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from testsmith.llm import LLM
from testsmith.sandbox import Limits, run_pytest
from testsmith.subjects import Subject, get_subject

CATEGORIES = ("normal", "boundary", "invalid")

STRUCTURED_PROMPT = """You are TestSmith, a senior Python test engineer. Write pytest unit tests that would \
expose real defects in the function below.

## Specification
{spec}

## Implementation under test
```python
{source}
```

## How tests import it
```python
{import_line}
```

## Requirements
- Write at least {min_tests} independent test functions covering three categories:
  * "normal": typical valid inputs,
  * "boundary": values exactly at, just below and just above every limit or threshold in the specification,
  * "invalid": inputs the specification says must be rejected (assert the exact exception type with pytest.raises).
- Derive every expected value from the SPECIFICATION by hand. Never compute the expected value by calling \
the function under test or by copying its formula.
- Each test checks one behaviour and uses precise assertions on the result (not just "no exception").
- Only use pytest and the Python standard library. No network, files, randomness or sleeping.
- Test names must be unique, start with "test_" and describe the behaviour.

## Output format
Return ONLY a JSON object, no prose, in this form:
{{"helpers": "<optional module-level helper code, e.g. small factory functions, or empty string>",
  "tests": [{{"name": "test_...", "category": "normal|boundary|invalid",
             "rationale": "<one sentence: which bug this test would catch>",
             "code": "def test_...():\\n    ..."}}]}}
"""

NAIVE_PROMPT = """Write pytest unit tests for the following Python function.

```python
{source}
```

Import it with: `{import_line}`
Return only the Python test code.
"""

FEEDBACK_PROMPT = """You are TestSmith. Your earlier tests for the function below PASS on the correct \
implementation but did NOT detect the following faulty versions. Write additional tests that fail on these \
faulty versions and pass on the correct implementation.

## Specification
{spec}

## Correct implementation
```python
{source}
```

## How tests import it
```python
{import_line}
```

## Existing test names (do not repeat them)
{existing}

## Undetected faulty versions (unified diff against the correct implementation)
{survivors}

## Requirements
- For each faulty version write at least one test. Express it as a general behaviour from the specification, \
not as a check tied to the exact faulty code, so it would also catch similar bugs.
- Derive expected values from the specification by hand; use pytest.raises for rejected inputs.
- Only pytest and the standard library. Unique names starting with "test_".

## Output format
Return ONLY a JSON object: {{"helpers": "", "tests": [{{"name": "...", "category": "normal|boundary|invalid", \
"rationale": "...", "code": "def test_...():\\n    ..."}}]}}
"""


@dataclass
class GeneratedTest:
    name: str
    category: str
    rationale: str
    code: str


@dataclass
class Suite:
    style: str
    subject: str
    tests: list[GeneratedTest] = field(default_factory=list)
    helpers: str = ""
    dropped: list[dict] = field(default_factory=list)   # {name, stage, reason}
    generated_count: int = 0
    llm_usage: dict = field(default_factory=dict)
    source: str = ""

    def metadata(self) -> dict:
        return {t.name: {"category": t.category, "rationale": t.rationale} for t in self.tests}

    def to_json(self) -> dict:
        data = asdict(self)
        data["validity_rate"] = (round(len(self.tests) / self.generated_count, 3)
                                 if self.generated_count else None)
        return data


# ------------------------------------------------------------------ parsing
def _strip_fences(text: str) -> str:
    m = re.search(r"```(?:json|python)?\s*\n(.*?)```", text, re.S)
    return m.group(1) if m else text


def parse_structured(text: str) -> tuple[str, list[GeneratedTest]]:
    body = _strip_fences(text).strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("LLM response contains no JSON object")
    data = json.loads(body[start:end + 1])
    tests = []
    for raw in data.get("tests", []):
        category = str(raw.get("category", "normal")).lower()
        tests.append(GeneratedTest(name=str(raw.get("name", "")), rationale=str(raw.get("rationale", "")),
                                   category=category if category in CATEGORIES else "normal",
                                   code=str(raw.get("code", ""))))
    return str(data.get("helpers", "") or ""), tests


def parse_naive(text: str) -> tuple[str, list[GeneratedTest]]:
    code = _strip_fences(text)
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ValueError(f"naive response is not valid Python: {exc}") from exc
    lines = code.splitlines()
    helpers, tests = [], []
    for node in tree.body:
        start = (node.decorator_list[0].lineno if getattr(node, "decorator_list", None) else node.lineno) - 1
        segment = "\n".join(lines[start:node.end_lineno])
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            tests.append(GeneratedTest(node.name, "-", "", segment))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            tests.append(GeneratedTest(node.name, "-", "", segment))
        else:
            helpers.append(segment)
    return "\n".join(helpers), tests


# ---------------------------------------------------------------- rendering
def _function_name(code: str) -> str | None:
    m = re.search(r"^(?:@.*\n)*\s*(?:async\s+)?(?:def|class)\s+(\w+)", code, re.M)
    return m.group(1) if m else None


def normalise(tests: list[GeneratedTest], taken: set[str] | None = None) -> tuple[list[GeneratedTest], list[dict]]:
    """Drop tests that do not parse; make names unique and match the code."""
    taken = set(taken or ())
    kept, dropped = [], []
    for t in tests:
        try:
            ast.parse(t.code)
        except SyntaxError as exc:
            dropped.append({"name": t.name, "stage": "syntax", "reason": str(exc)})
            continue
        actual = _function_name(t.code)
        if actual is None:
            dropped.append({"name": t.name, "stage": "syntax", "reason": "no test function found"})
            continue
        name, i = actual, 2
        while name in taken:
            name, i = f"{actual}_{i}", i + 1
        code = t.code if name == actual else re.sub(rf"\b(def|class)\s+{actual}\b", rf"\1 {name}", t.code, count=1)
        taken.add(name)
        kept.append(GeneratedTest(name, t.category, t.rationale, code))
    return kept, dropped


def render(subject: Subject, tests: list[GeneratedTest], helpers: str = "", style: str = "") -> str:
    parts = [f'"""Tests generated by TestSmith ({style}) for subject {subject.id}."""',
             "import math", "from decimal import Decimal", "", "import pytest", "",
             subject.import_line, ""]
    if helpers.strip():
        parts += [helpers.strip(), ""]
    for t in tests:
        if t.category != "-" or t.rationale:
            parts.append(f"# [{t.category}] {t.rationale}".rstrip())
        parts += [t.code.rstrip(), "", ""]
    return "\n".join(parts).rstrip() + "\n"


# ------------------------------------------------------------- validity filter
def validity_filter(subject: Subject, suite: Suite, backend: str = "auto",
                    limits: Limits | None = None) -> Suite:
    """Keep only tests that pass on the reference implementation."""
    if not suite.tests:
        return suite
    source = render(subject, suite.tests, suite.helpers, suite.style)
    res = run_pytest(subject.files_for(subject.source), source, backend=backend, limits=limits or Limits())
    if not res.outcomes:  # whole file failed to import: report and drop everything
        reason = (res.stdout + res.stderr).strip().splitlines()[-1:] or ["collection error"]
        suite.dropped += [{"name": t.name, "stage": "validity", "reason": reason[0][:300]} for t in suite.tests]
        suite.tests = []
        return suite
    keep = []
    for t in suite.tests:
        results = {k: v for k, v in res.outcomes.items() if k.split("[")[0] == t.name or k.startswith(t.name + "::")}
        bad = [k for k, v in results.items() if v in ("failed", "error")]
        if results and not bad:
            keep.append(t)
        else:
            reason = res.messages.get(bad[0], "failed on reference") if bad else "not collected"
            suite.dropped.append({"name": t.name, "stage": "validity", "reason": reason})
    suite.tests = keep
    return suite


# ---------------------------------------------------------------- pipelines
def generate_naive(subject: Subject, llm: LLM) -> Suite:
    prompt = NAIVE_PROMPT.format(source=subject.source.strip(), import_line=subject.import_line)
    helpers, tests = parse_naive(llm.complete(prompt, f"naive:{subject.id}").text)
    tests, dropped = normalise(tests)
    suite = Suite("naive", subject.id, tests, helpers, dropped, generated_count=len(tests) + len(dropped))
    suite.llm_usage = llm.usage()
    suite.source = render(subject, suite.tests, suite.helpers, "naive")
    return suite


def structured_prompt(subject: Subject, min_tests: int = 12) -> str:
    return STRUCTURED_PROMPT.format(spec=subject.spec.strip(), source=subject.source.strip(),
                                    import_line=subject.import_line, min_tests=min_tests)


def generate_structured(subject: Subject, llm: LLM, backend: str = "auto", min_tests: int = 12) -> Suite:
    helpers, raw = parse_structured(llm.complete(structured_prompt(subject, min_tests),
                                                 f"structured:{subject.id}").text)
    tests, dropped = normalise(raw)
    suite = Suite("structured", subject.id, tests, helpers, dropped, generated_count=len(raw))
    validity_filter(subject, suite, backend)
    suite.llm_usage = llm.usage()
    suite.source = render(subject, suite.tests, suite.helpers, "structured")
    return suite


def feedback_prompt(subject: Subject, suite: Suite, survivors: list[dict]) -> str:
    blocks = [f"### {m['variant']}\n```diff\n{m['diff'].strip()}\n```" for m in survivors]
    return FEEDBACK_PROMPT.format(spec=subject.spec.strip(), source=subject.source.strip(),
                                  import_line=subject.import_line,
                                  existing="\n".join(f"- {t.name}" for t in suite.tests) or "- (none)",
                                  survivors="\n\n".join(blocks))


def generate_testsmith(subject: Subject, llm: LLM, backend: str = "auto", min_tests: int = 12,
                       feedback_rounds: int = 1) -> Suite:
    from testsmith.fault_runner import evaluate
    import tempfile

    suite = generate_structured(subject, llm, backend, min_tests)
    suite.style = "testsmith"
    for _ in range(feedback_rounds):
        if not suite.tests:
            break
        source = render(subject, suite.tests, suite.helpers, "testsmith")
        with tempfile.TemporaryDirectory() as tmp:
            public = evaluate(subject, source, suite_name="feedback", split="public",
                              backend=backend, run_dir=Path(tmp))
        survivors = [m for m in public["mutants"] if not m["killed"]]
        if not survivors:
            break
        helpers, raw = parse_structured(llm.complete(feedback_prompt(subject, suite, survivors),
                                                     f"feedback:{subject.id}").text)
        new, dropped = normalise(raw, {t.name for t in suite.tests})
        suite.generated_count += len(raw)
        suite.dropped += dropped
        extra = Suite("testsmith", subject.id, new, "\n".join(x for x in (suite.helpers, helpers) if x.strip()))
        validity_filter(subject, extra, backend)
        suite.tests += extra.tests
        suite.helpers = extra.helpers
        suite.dropped += extra.dropped
    suite.llm_usage = llm.usage()
    suite.source = render(subject, suite.tests, suite.helpers, "testsmith")
    return suite


def generate(style: str, subject: Subject, llm: LLM, backend: str = "auto") -> Suite:
    if style == "naive":
        return generate_naive(subject, llm)
    if style == "structured":
        return generate_structured(subject, llm, backend)
    if style == "testsmith":
        return generate_testsmith(subject, llm, backend)
    raise ValueError(f"unknown style {style!r}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Generate a pytest suite with an LLM.")
    p.add_argument("--subject", default="pricing")
    p.add_argument("--style", default="testsmith", choices=["naive", "structured", "testsmith"])
    p.add_argument("--provider", default="replay", choices=["anthropic", "openai", "replay"])
    p.add_argument("--model", default=None)
    p.add_argument("--backend", default="auto", choices=["auto", "docker", "local"])
    p.add_argument("--out", type=Path, default=None, help="write the rendered test file here")
    p.add_argument("--dump-prompt", action="store_true", help="print the first prompt and exit")
    args = p.parse_args(argv)
    subject = get_subject(args.subject)
    if args.dump_prompt:
        print(NAIVE_PROMPT.format(source=subject.source.strip(), import_line=subject.import_line)
              if args.style == "naive" else structured_prompt(subject), end="")
        return 0
    suite = generate(args.style, subject, LLM(args.provider, args.model), args.backend)
    out = args.out or Path(f"generated_{subject.id.replace(':', '_')}_{args.style}.py")
    out.write_text(suite.source, encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(suite.to_json(), indent=2), encoding="utf-8")
    print(f"{len(suite.tests)} tests kept of {suite.generated_count} generated "
          f"({len(suite.dropped)} dropped) -> {out}")
    for d in suite.dropped:
        print(f"  dropped {d['name']} [{d['stage']}]: {d['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
