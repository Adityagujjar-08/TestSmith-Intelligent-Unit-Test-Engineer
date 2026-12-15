# PROGRESS

Dated log, updated at least weekly. Do not rewrite history — append new weeks.

---

## Week 1 — 2026-12-08 · Reference and faulty code setup

**Completed**
- Project proposal `docs/proposal.md` (requirements, dataset/license review, architecture, evaluation plan, milestones, risks, roles).
- Reference business function `testsmith/targets/pricing.py::calculate_order_total` (validation, bulk/tier/coupon discounts, shipping, VAT, ROUND_HALF_UP).
- 14 seeded faulty variants in `testsmith/mutants.py`: 7 public, 7 hold-out, each a reviewed single-idea patch that must match the reference exactly once.
- Human baseline suite `tests/human/test_pricing_baseline.py` (15 tests: normal, boundary, invalid input).
- Fault runner `testsmith/fault_runner.py`: per-variant temp workspace, child process with CPU/memory/time limits, JUnit parsing, kill matrix, `summary.json` + logs per run.

**Contributors** — Member A: pricing function, mutants · Member B: fault runner · Member C: human tests · Member D: proposal *(edit to match the team)*

**Experiment: human baseline vs. seeded faults**

| Metric | Value |
|--------|-------|
| Tests (valid on reference) | 15 / 15 |
| False alarms | 0 |
| Fault detection — public | 7 / 7 = 1.00 |
| Fault detection — hold-out | 2 / 7 = 0.29 |
| Runtime (15 variants) | ≈ 5 s |

Surviving hold-out mutants: H02 (FLAT5 below zero), H03 (negative price accepted), H04 (bool quantity), H06 (case-sensitive coupon), H07 (case-sensitive tier).
Interpretation: the human suite is shaped around the obvious thresholds (the public mutants) and misses validation and normalisation bugs. This is the gap TestSmith should close.

**Design decisions**
- Mutants stored as text patches instead of copied files → reviewable, single-change, fail-fast if the reference changes.
- A mutant counts as killed only by tests that pass on the reference, so wrong tests can't inflate the score.

**Obstacles / fixes**
- Tests need to import the *variant*, not the installed package → runner builds a fresh `testsmith/` package copy per variant and points `PYTHONPATH` at it.

**Next week (Week 2)** — Docker sandbox with `--network none`, read-only FS and cgroup limits; statement + branch coverage via `coverage.py`; CI workflow running the human suite.

**Commits** — tag `week-1` *(add link after push)*

---

## Week 2 — YYYY-MM-DD *(set to the day you push)* · Sandbox and coverage

**Completed**
- `testsmith/sandbox.py`: one `run_pytest()` interface, two backends.
  - `docker`: fresh container per run, `--network none`, read-only root FS, non-root user (65534), `--cap-drop ALL`, `no-new-privileges`, memory/CPU/PID limits, killed on timeout, removed after use. Image: `sandbox/Dockerfile`.
  - `local` fallback: temp dir, scrubbed environment, rlimits (CPU, address space, file size), own process group killed on timeout, `sitecustomize` hook that blocks socket connections.
- Statement + branch coverage of the module under test (coverage.py, measured on the reference run only).
- `testsmith/subjects.py`: a *Subject* = spec + reference + import line + public/hold-out variants + human tests. The runner no longer hard-codes the pricing function.
- `testsmith/explain.py`: Reach → Infect → Propagate explanations for each fault (`killed`, `not reached`, `reached, not detected`) and per-test verdicts (`unique`, `redundant`, `weak`).
- Fault runner rewritten on top of the sandbox; variants run in parallel (4 workers).
- CI (`.github/workflows/ci.yml`): unit tests + human baseline + fault runner (local), and a second job that builds the Docker image and runs the fault runner with `--backend docker`.
- Unit tests for the sandbox (network blocked, infinite loop stopped, no file leakage between runs, coverage) and for the seeded mutants.

**Experiment: human baseline, now with coverage**

| Metric | Value |
|--------|-------|
| Statement / branch coverage | 0.855 / 0.696 |
| FDR public / hold-out | 1.00 / 0.29 |
| Tests that kill no fault | 8 of 15 |

All 5 surviving hold-out faults are *reached, not detected*: the faulty lines run, but no test uses the input that triggers them (bool quantity, negative price, lower-case coupon/tier, FLAT5 on a < 5.00 basket). So coverage alone (85 %) overstates the suite's strength. This is a key argument for mutation-based evaluation.

**Obstacles / fixes**
- Coverage reported "no data": coverage.py's `*` in `include` does not cross `/`. Fixed with `*/<relpath>`.
- Timeouts left grandchild processes running → child now calls `setsid()` and the whole process group is killed.
- The Docker daemon is not available in every dev environment → `--backend auto` falls back to `local` and the summary records which backend ran.

**Next week (Week 3)** — LLM test generator (normal/boundary/invalid with rationale), validity filter, response cache.

**Commits** — tag `week-2`

---

## Week 3 — YYYY-MM-DD *(set to the day you push)* · LLM test generator

**Completed**
- `testsmith/llm.py`: providers `anthropic`, `openai`, `replay`. Temperature 0. Every call is cached in `llm_cache/<prompt-sha>__<model>.json` (prompt, response, model, token usage). `replay` answers only from the cache, so CI and graders reproduce results without an API key.
- `testsmith/generator.py`, three suite styles:
  - `naive`: one plain "write pytest tests" prompt, used as-is (LLM-only baseline).
  - `structured`: TestSmith prompt with spec + code. Asks for normal / boundary / invalid tests, each with a one-line rationale, as JSON. Expected values must be derived from the spec, not by calling the function.
  - `testsmith`: structured + **validity filter** (tests failing on the reference are dropped and logged) + one **feedback round** that runs the suite on *public* faults only and asks for tests targeting survivors. Hold-out faults are never shown to the LLM.
- Robust parsing: JSON in code fences, syntax-error tests dropped, duplicate names renamed.
- Unit tests for parsing, rendering, validity filter and cache replay.

**Experiment: pricing function**

| Suite | Tests | Valid | FDR public | FDR hold-out | Stmt / branch cov. |
|-------|------:|------:|-----------:|-------------:|-------------------:|
| Human baseline | 15 | 15 | 1.00 | 0.29 | 0.86 / 0.70 |
| Naive LLM | 11 | 11 | 0.14 | 0.00 | 0.84 / 0.65 |
| TestSmith | 32 (61 cases) | 32 | 1.00 | 1.00 | 1.00 / 1.00 |

The feedback round was not triggered: the structured suite already killed every public fault.
**Caveat:** these two responses were written by Claude Opus 5.5 in a chat session from the exact prompts (no API key was available), then stored with `python -m testsmith.llm store` and labeled `provider: manual`. The same model also wrote the hold-out mutants, so the hold-out result for *pricing* may be optimistic. Official numbers must be regenerated with `--provider anthropic|openai`; MBPP (Week 4) uses automatically generated mutants to remove this bias.

**Observations**
- The naive suite passes on correct code but is mostly happy-path, and it checks only the field it is "about" (e.g. `discount`), so most faults go undetected even though the faulty lines are executed (*reached, not detected*).
- Coverage hides this: naive 84 % statement coverage vs. 0.07 overall fault detection.

**Obstacles / fixes**
- Faults on continuation lines of multi-line statements were wrongly reported as *not reached*: coverage.py records only a statement's first line. Fixed by mapping changed lines to their enclosing statement.
- Parametrized cases produced noisy per-test verdicts → verdicts are now per test function.

**Next week (Week 4)** — MBPP loader and automatic AST mutation operators.

**Commits** — tag `week-3`

---

## Week 4 — YYYY-MM-DD *(set to the day you push)* · MBPP and automatic mutation

**Completed**
- `testsmith/mbpp.py`: downloads MBPP (CC BY 4.0) to the git-ignored `data/raw/`, finds the function under test from the asserts, builds the spec (problem text + signature), and turns MBPP's 3 asserts into the human baseline file. `sample` picks tasks deterministically from the official test split (ids 11–510), skipping tasks with setup code, I/O or randomness.
- `testsmith/ast_mutator.py`: 8 operator families (AOR, ROR, LCR, COND, UOI, CRP, RET, CALL). One change per mutant; no-op and duplicate mutants are removed; docstrings are left alone. Selection and the public/hold-out split (50/50) are seeded.
- The reference is normalised with `ast.unparse`, so mutant diffs and coverage line numbers match exactly.
- The fault runner counts a mutant that crashes before any test runs (e.g. at import) as killed, with its own explanation.
- Unit tests for the mutator.

**Experiment: MBPP human baseline (3 asserts per task), seed 0, 6 tasks**

| Task | Function | Mutants | FDR | Stmt / branch cov. |
|------|----------|--------:|----:|-------------------:|
| 37 | sort_mixed_list | 6 | 1.00 | 1.00 / 1.00 |
| 67 | bell_number | 12 | 0.83 | 1.00 / 1.00 |
| 141 | pancake_sort | 12 | 0.92 | 1.00 / 1.00 |
| 212 | fourth_Power_Sum | 9 | 1.00 | 1.00 / 1.00 |
| 430 | parabola_directrix | 8 | 1.00 | 1.00 / 1.00 |
| 442 | positive_count | 9 | 1.00 | 1.00 / 1.00 |

MBPP functions are small and their 3 asserts already reach every line, so there is little room above the human baseline. On MBPP the more useful question is whether generated tests are *valid* (correct expected values) while staying as strong as the human asserts.

**Obstacles / fixes**
- A mutant that crashed at import had `killed = True` but no killing test, which crashed the explainer → handled explicitly.
- Some operators create infinite loops (e.g. negated `while` condition) → CPU rlimit 5 s + timeout = killed by timeout.

**Next week (Week 5)** — evaluation harness: human vs. naive LLM vs. structured vs. TestSmith across subjects.

**Commits** — tag `week-4`

---

## Week 5 — YYYY-MM-DD *(set to the day you push)* · Evaluation harness

**Completed**
- `testsmith/evaluate.py`: runs every suite (`human`, `naive`, `structured`, `testsmith`) on every subject (pricing + 6 sampled MBPP tasks) and writes `metrics.csv`, `aggregate.csv`, `report.md`, `run.json` and the per-suite fault-runner artifacts. `results/LATEST` points to the newest run.
- Fault detection is micro-averaged: all mutants pooled across subjects.
- **Possibly-equivalent faults**: a fault that survives *every* suite is flagged and reported separately; `fdr_adjusted` excludes them. They are never removed silently.
- Replay fixtures for the MBPP subjects and for the 3 feedback rounds that were triggered (labeled `provider: manual`, written by Claude Opus 5.5 from the exact prompts).

**Experiment** — run `20261208T131921Z_replay` (replay, local backend, seed 0)

| Suite | Valid tests | Validity | FDR public | FDR hold-out | FDR adjusted | Stmt / branch cov. |
|-------|-----------:|---------:|-----------:|-------------:|-------------:|-------------------:|
| Human | 32 | 1.00 | 0.944 | 0.824 | 0.925 | 0.98 / 0.96 |
| Naive LLM | 30 | 1.00 | 0.778 | 0.765 | 0.806 | 0.98 / 0.95 |
| Structured (no feedback) | 98 | 0.94 | 0.917 | 0.912 | 0.955 | 1.00 / 1.00 |
| **TestSmith** | 102 | 0.94 | 0.944 | **0.971** | **1.000** | 1.00 / 1.00 |

**Findings**
- TestSmith detects 97 % of hold-out faults vs. 82 % for the human tests and 77 % for the naive LLM prompt.
- The naive LLM suite has the same coverage as the human one but detects fewer faults. Coverage is not test strength.
- **Validity filter matters on MBPP 430** (parabola directrix): 6 of 12 spec-derived tests were dropped because MBPP's reference solution does not implement the textbook directrix formula. A "false alarm" against the reference can be a real bug in the reference; we log these for review instead of hiding them.
- The feedback round only fired on 3 tasks. For two of them (67 M04, 141 M02) the LLM answered, correctly, that the surviving fault is **equivalent** (it changes nothing observable). For 430 it added 4 tests that killed the public survivor and also raised hold-out detection from 0.50 to 1.00.
- 3 faults survive every suite (possibly equivalent): mbpp:67: H03-CRP, M04-CRP; mbpp:141: M02-ROR.

**Limitations noted** — 7 subjects is small; manual fixtures report 0 tokens; the pricing hold-out result is optimistic (same model wrote the faults; see Week 3).

**Next week (Week 6)** — Streamlit dashboard.

**Commits** — tag `week-5`

---

## Week 6 — YYYY-MM-DD *(set to the day you push)* · Test-quality dashboard

**Completed**
- `app/dashboard.py` (Streamlit), three tabs:
  - **Overview**: fault detection by suite (public vs. hold-out bar chart), aggregate and per-subject tables, possibly-equivalent faults, run notes.
  - **Inspect a suite**: headline metrics; every faulty variant with *caught / missed* and the reason (killed by which test and how, *not reached*, *reached, not detected*); the code diff of any variant; per-test verdicts (*unique / redundant / weak*) with category and the generator's rationale; kill matrix; tests dropped by the validity filter; the exact test file.
  - **Try it**: paste a description and a function, pick provider/style; TestSmith generates tests, filters them, creates AST faults and shows the same report.
- Headless smoke tests with `streamlit.testing.AppTest` (render + switching suites).
- Screenshots in `docs/img/`.

**Design decision** — fault explanations are computed deterministically from coverage, the diff and test outcomes, not written by the LLM. This keeps them faithful: the dashboard cannot claim a test "checks rounding" unless that test actually failed on the rounding fault. The LLM's own *rationale* for each test is shown next to its measured effect, so readers can see when the rationale over-promises (a test whose rationale names a bug but whose verdict is *weak*).

**Next week (Week 7)** — robustness experiments: different seeds / mutant samples, ablations, error analysis.

**Commits** — tag `week-6`

---

## Week 7 — YYYY-MM-DD *(set to the day you push)* · Experiments and error analysis

**Completed**
- `testsmith/experiments.py` → `results/<run>/experiments.md|json`:
  1. Re-evaluation of the same test files on the **exhaustive** AST fault set of every MBPP task (78 faults vs. 56 in the main run).
  2. Detection rate per fault type for each suite.
  3. Contribution of TestSmith's normal / boundary / invalid tests.
  4. Effect of the feedback round on public vs. hold-out faults.
- Sandbox security tests: a 3 GB allocation is contained (MemoryError inside the sandbox, run continues) and secrets such as `ANTHROPIC_API_KEY` are not visible to generated tests.

**Results** (see `experiments.md`)

*Exhaustive MBPP faults (78):* human 0.949 · naive 0.936 · structured 0.910 · TestSmith 0.949. On small MBPP functions, TestSmith matches the human asserts but does not beat them. The structured-only suite is lower because of task 430: the validity filter correctly dropped its spec-based tests, and only the feedback round restored detection.

*By fault type (main run):*
- On the pricing faults, the naive suite misses all **validation** (0/5), **boundary** (0/3) and **rounding** (0/1) faults; human tests catch 1/5 validation faults.
- Structured / TestSmith catch 5/5, 3/3 and 1/1.
- On generic AST operators all suites are close (AOR 20–22/22, CRP 17–18/20).

*Test categories (TestSmith):*
- **Invalid-input** tests are mostly *weak* against seeded faults (10 of 14), yet they are the only ones catching 3 faults.
- **Boundary** tests are mostly *redundant* with each other (28 of 32) but catch 2 faults alone.
- Cutting either category would lose faults.

*Feedback round:* +3 LLM calls, +4 tests; public FDR +0.027, hold-out FDR **+0.059**. The gain on unseen faults is at least as large as on the faults shown to the LLM, so there is no sign of overfitting to the public faults.

**Design changes**
- Experiment 1 was planned as "3 random fault seeds". But 5 of 6 MBPP functions have fewer than 20 candidate faults, so seeds barely change the fault set. Switched the default to exhaustive mutation (`--seeds 1 2 3 --max-mutants 20` still available).

**Next week (Week 8)** — final report, README, demo script.

**Commits** — tag `week-7`

---

## Week 8 — YYYY-MM-DD *(set to the day you push)* · Final report and demo

**Completed**
- `docs/final_report.md`: requirement-by-requirement mapping, method, final metrics, sandbox rationale, limitations, reproduction steps.
- README rewritten with final results, architecture, install/run/test instructions and dashboard screenshot.
- `scripts/demo.sh`: unit tests → human baseline → TestSmith generation → full evaluation → dashboard.
- MIT license; version 1.0.0.

**Final metrics** (pooled over pricing + 6 MBPP tasks, 84 faults): hold-out fault detection — human 0.824, naive LLM 0.765, structured 0.912, **TestSmith 0.971** (1.000 adjusted for possibly-equivalent faults), 0 false alarms, 100 % statement and branch coverage.

**Open items / limitations** — regenerate LLM responses with a real API model and a larger MBPP sample (`--mbpp-n 50`) for independent final numbers (see report §6); add a per-test PID limit to the local sandbox.

**Commits** — tag `week-8`
