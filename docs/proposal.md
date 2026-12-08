# TestSmith — Intelligent Unit-Test Engineer · Project Proposal

*Version 1.0 · committed in Week 1 (2026-12-08)*

## 1. Problem statement
Developers write too few tests, and the tests they write often only cover the
happy path. LLMs can produce tests quickly, but "many tests" is not the same as
"good tests": generated tests can be wrong (fail on correct code), redundant, or
too weak to catch real bugs. TestSmith generates unit tests for Python functions
**and measures whether those tests actually expose deliberately introduced
defects**, running everything in a restricted sandbox.

## 2. Intended users
* **Developers** who want a starting test suite for a function and an honest
  report of how strong it is.
* **Reviewers / team leads** who want to see which bugs a suite would miss.
* **Students and instructors** studying test adequacy and mutation testing.

## 3. Running example (business logic under test)
`testsmith/targets/pricing.py::calculate_order_total` prices an order for a
small EU web shop: input validation, bulk discount, loyalty tiers, coupons,
country-dependent shipping and VAT, cent rounding. It has many boundaries
(≥ 10 items, ≥ 50.00 free shipping, 1–100 quantity, 2-decimal prices) and many
invalid-input paths — exactly where weak tests fail. 14 seeded faulty variants
(7 public, 7 hold-out) give measurable ground truth. MBPP problems extend the
evaluation to many small functions from Week 4.

## 4. Functional requirements
| ID | Requirement | Planned week |
|----|-------------|--------------|
| FR1 | Read a function description (docstring/spec) and a candidate implementation | 1 (format) · 3 (LLM) |
| FR2 | Generate normal, boundary and invalid-input test cases, each tagged with its category and rationale | 3 |
| FR3 | Run generated tests on the reference and on faulty variants | 1 (runner) · 2 (sandbox) |
| FR4 | Collect assertion failures, exceptions and statement/branch coverage | 1 (failures) · 2 (coverage) |
| FR5 | Test-quality dashboard explaining detected and missed faults | 6 |
| FR6 | Compare generated tests with baseline and human-written tests | 1 (human) · 5 (comparison) |

## 5. Non-functional requirements
| ID | Requirement | How we meet it |
|----|-------------|----------------|
| NFR1 | Untrusted tests run only in a restricted, disposable sandbox | W1: child process in a fresh temp dir, clean env. W2: Docker container, read-only FS, non-root, `--network none`, removed after each run |
| NFR2 | CPU / memory / time limits, no network | W1: `RLIMIT_CPU`, `RLIMIT_AS`, wall-clock timeout. W2: container cgroup limits + no network |
| NFR3 | Keep exact test artifacts, seeds, stdout/stderr | Every run writes `runs/<timestamp>_<name>/` with the test file, each variant's source, logs and `summary.json` |
| NFR4 | Hold-out faulty variants, not public tests alone | Mutants are split `public` / `holdout`; hold-out ones are never put in prompts or used for tuning; headline metric is hold-out fault-detection rate |
| NFR5 | No secrets in the repo | API keys only via environment variables / `.env` (git-ignored) |

## 6. Dataset access and license review
* **MBPP (Mostly Basic Python Problems)** — Austin et al., 2021,
  `google-research/google-research/mbpp`. ~974 problems (427 in the
  hand-verified "sanitized" subset), each with a description, reference solution
  and 3 assert tests. License **CC BY 4.0**: use and redistribution allowed with
  attribution. We will download it with a script rather than commit a copy, and
  cite the paper in the README.
* **Own business function and mutants** — written by the team and released
  under the repository's license.
* **LLM** — accessed via API; no proprietary data is sent, only function
  source and descriptions.

## 7. Architecture
```
                ┌──────────────────────┐
 spec + code ──▶│ 1. Test Generator    │  LLM prompt → pytest file
                │    (normal/boundary/ │  (each test tagged + rationale)
                │     invalid)         │
                └──────────┬───────────┘
                           ▼
                ┌──────────────────────┐
                │ 2. Validity filter   │  run on reference: drop tests that fail
                └──────────┬───────────┘  (false alarms) or crash
                           ▼
 reference ───▶ ┌──────────────────────┐      ┌───────────────────┐
 + mutants      │ 3. Sandbox runner    │─────▶│ run artifacts     │
 (public/       │  container, limits,  │      │ logs, junit, cov  │
  holdout)      │  no network          │      └─────────┬─────────┘
                └──────────────────────┘                ▼
                                             ┌───────────────────┐
                                             │ 4. Evaluator      │ kill matrix,
                                             │                   │ FDR, coverage
                                             └─────────┬─────────┘
                                                       ▼
                                             ┌───────────────────┐
                                             │ 5. Dashboard +    │ why each test
                                             │    explanations   │ matters / is weak
                                             └───────────────────┘
```

## 8. Baselines and evaluation plan
**Test suites compared**
1. *Human* — `tests/human/test_pricing_baseline.py` (and MBPP's 3 given asserts).
2. *Naive LLM* — single prompt "write pytest tests for this function".
3. *TestSmith* — structured prompt (categories + rationale) + validity filter +
   optional feedback loop using **public** surviving mutants only.

**Metrics**
* Fault-detection rate (mutation score) — public and **hold-out** separately.
* False alarms — tests that fail on the correct reference.
* Statement and branch coverage on the reference.
* Test validity — share of generated tests that run and pass on the reference.
* Runtime and number of LLM calls / tokens per function.

**Week 1 result (human baseline on the pricing function):** 15 tests, 0 false
alarms, fault detection public 7/7 = 1.00, hold-out 2/7 = 0.29. The hold-out
gap (validation, case-handling, negative-amount bugs) is the target TestSmith
must close.

## 9. Milestones
| Week | Deliverable |
|------|-------------|
| 1 | Proposal, reference business function, 14 seeded mutants, human baseline, fault runner |
| 2 | Docker sandbox (no network, CPU/mem/time limits), coverage collection |
| 3 | LLM test generator (normal/boundary/invalid + rationale), validity filter |
| 4 | MBPP loader + automatic AST mutation operators for MBPP functions |
| 5 | Evaluation harness: human vs naive LLM vs TestSmith, metrics tables |
| 6 | Streamlit dashboard: kill matrix, coverage, fault explanations |
| 7 | Hold-out experiments, ablations, robustness, error analysis |
| 8 | Final metrics, limitations, demo, report |

## 10. Risks and mitigations
| Risk | Mitigation |
|------|------------|
| Generated code is malicious or loops forever | Sandbox, limits, no network, timeouts |
| Equivalent mutants make FDR look worse | Manual review of seeded mutants; for MBPP, mark mutants that no test (human or generated) ever kills for review |
| LLM invents wrong expected values | Validity filter on reference; report false-alarm rate |
| Overfitting prompts to known mutants | Hold-out split never shown to generator |
| API cost / rate limits | Cache responses by (prompt hash, model, seed); small MBPP subset first |
| Docker unavailable on a member's machine | Subprocess fallback runner (Week 1 version) kept working |

## 11. Team responsibilities
*(replace names)*
| Member | Responsibility |
|--------|----------------|
| Member A | Reference functions, mutants, MBPP data pipeline |
| Member B | Sandbox runner, coverage, CI |
| Member C | LLM test generator, prompts, validity filter |
| Member D | Evaluation, dashboard, documentation |
