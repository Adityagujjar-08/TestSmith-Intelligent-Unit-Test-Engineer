# TestSmith — Intelligent Unit-Test Engineer

TestSmith uses an LLM to write unit tests for Python functions, then **checks whether those tests
actually catch bugs**. Every suite is run in a sandbox against a correct reference implementation
and against deliberately faulty variants (mutants), some of which are *held out* and never shown
to the generator. The dashboard reports how many faults the tests catch, why each fault was caught
or missed, and which tests matter.

> Status: **complete (Week 8 of 8)**. Final report: [`docs/final_report.md`](docs/final_report.md) ·
> Proposal: [`docs/proposal.md`](docs/proposal.md) · Weekly log: [`PROGRESS.md`](PROGRESS.md)

![Dashboard](docs/img/dashboard_overview.png)

## Final results

Run `results/20261208T131921Z_replay`: pricing function + 6 MBPP tasks, 84 faults, replay cache, local sandbox.

| Suite | Valid tests | Faults found: public | Faults found: **hold-out** | Adjusted* | Stmt / branch coverage |
|-------|-----------:|---------------------:|---------------------------:|----------:|-----------------------:|
| Human tests | 32 | 0.944 | 0.824 | 0.925 | 0.98 / 0.96 |
| Naive LLM prompt | 30 | 0.778 | 0.765 | 0.806 | 0.98 / 0.95 |
| Structured prompt + validity filter | 98 | 0.917 | 0.912 | 0.955 | 1.00 / 1.00 |
| **TestSmith** (+ feedback on public faults) | 102 | 0.944 | **0.971** | **1.000** | 1.00 / 1.00 |

\* excluding 3 faults that no suite detects (possibly equivalent).

On the realistic business function, the human suite finds 2/7 hold-out faults, the naive LLM prompt 0/7 and TestSmith 7/7.
On small MBPP functions TestSmith matches MBPP's own asserts (0.949 on all 78 possible faults) but does not beat them.

> ⚠️ **About these numbers.** No LLM API key was available while this was built. The recorded LLM responses in
> `llm_cache/` were written by Claude Opus 5.5 in a chat session from the exact prompts, and are labeled
> `provider: manual`. The same model also wrote the pricing hold-out faults, so the pricing hold-out score is
> optimistic. Re-run with `--provider anthropic` or `--provider openai` for independent numbers. Everything else
> (sandbox, mutants, metrics) is unchanged by this.

## How it works

```
spec + code ─▶ LLM test generator ─▶ validity filter ─▶ sandbox runner ─▶ evaluator ─▶ dashboard
              (normal / boundary /   (drop tests that   (reference +     (kill matrix,  (why caught /
               invalid + rationale)   fail on correct    public + hold-   coverage,      missed, which
                     ▲                code)              out variants)    explanations)  tests matter)
                     └──── feedback: surviving PUBLIC faults only ◀──┘
```

| Component | File |
|-----------|------|
| Business function under test (EU web-shop pricing) | `testsmith/targets/pricing.py` |
| 14 reviewed faults (7 public / 7 hold-out) | `testsmith/mutants.py` |
| Automatic AST mutation (8 operator families) | `testsmith/ast_mutator.py` |
| MBPP loader (CC BY 4.0, downloaded on demand) | `testsmith/mbpp.py` |
| Subjects (spec + reference + faults + human tests) | `testsmith/subjects.py` |
| Sandbox: Docker (`--network none`, read-only, non-root, limits) or local fallback | `testsmith/sandbox.py`, `sandbox/Dockerfile` |
| LLM client + reproducible response cache | `testsmith/llm.py`, `llm_cache/` |
| Test generator (naive / structured / TestSmith) + validity filter + feedback | `testsmith/generator.py` |
| Fault runner + explanations | `testsmith/fault_runner.py`, `testsmith/explain.py` |
| Evaluation harness and experiments | `testsmith/evaluate.py`, `testsmith/experiments.py` |
| Dashboard | `app/dashboard.py` |

## Install

```bash
git clone <your-repo-url> testsmith && cd testsmith
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[llm,dashboard,dev]"
docker build -t testsmith-sandbox:latest sandbox/       # optional, recommended
```

Python 3.10+. Without Docker the runner falls back to the local sandbox: a child process with rlimits, a
scrubbed environment and a network-blocking hook. That fallback is fine for development, but it is not a
security boundary. On Windows use WSL, or Docker for the limits.

## Run

```bash
pytest                                              # 55 unit + baseline tests
python -m testsmith.fault_runner tests/human/test_pricing_baseline.py      # one suite vs. faults
python -m testsmith.evaluate                         # full comparison from the replay cache (~2 min)
python -m testsmith.experiments                      # exhaustive faults, error analysis (~4 min)
streamlit run app/dashboard.py                       # dashboard
bash scripts/demo.sh                                 # all of the above
```

Fresh LLM generation:
```bash
export ANTHROPIC_API_KEY=...                        # or OPENAI_API_KEY (+ OPENAI_BASE_URL)
python -m testsmith.generator --subject pricing --style testsmith --provider anthropic
python -m testsmith.evaluate --provider anthropic --mbpp-n 20
```
Every new response is cached in `llm_cache/` (never the key), so the run can be replayed with `--provider replay`.

## Reproducibility and safety
- Every fault-runner run stores the exact test file, each variant's source, stdout/stderr per variant and
  `summary.json` (outcomes, coverage, explanations, seed, limits, backend).
- Mutant selection and the public/hold-out split are seeded. LLM calls use temperature 0 and are cached.
- Hold-out faults are never included in any prompt.
- API keys are read from the environment only. They are not passed into the sandbox, which a unit test checks.
- MBPP is downloaded to `data/raw/` (git-ignored), not committed.

## Data and licensing
MBPP: Austin et al., 2021, *Program Synthesis with Large Language Models*, CC BY 4.0.
Code: MIT (see `LICENSE`).
