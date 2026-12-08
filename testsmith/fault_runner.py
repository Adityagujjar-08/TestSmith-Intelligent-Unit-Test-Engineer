"""Run a test suite against a subject's reference and every faulty variant.

Usage
-----
    python -m testsmith.fault_runner tests/human/test_pricing_baseline.py
    python -m testsmith.fault_runner my_tests.py --subject mbpp:11 --split holdout
    python -m testsmith.fault_runner my_tests.py --backend docker

A mutant is *killed* when at least one *valid* test fails on it (or the run
times out). A test is valid only if it passes on the reference; tests that
fail on the reference are reported as false alarms and never count as kills.
Each run stores the exact test file, every variant's source, stdout/stderr
logs and ``summary.json`` (kill matrix, coverage, explanations, seed).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from testsmith.explain import assess_tests, explain_mutant
from testsmith.sandbox import Limits, SandboxResult, resolve_backend, run_pytest
from testsmith.subjects import Subject, Variant, get_subject


def _rate(group: list[dict]) -> float | None:
    return round(sum(r["killed"] for r in group) / len(group), 3) if group else None


def _save_logs(run_dir: Path, name: str, res: SandboxResult, source: str) -> None:
    (run_dir / "variants").mkdir(exist_ok=True)
    (run_dir / "variants" / f"{name}.py").write_text(source, encoding="utf-8")
    (run_dir / "logs").mkdir(exist_ok=True)
    (run_dir / "logs" / f"{name}.stdout.log").write_text(res.stdout, encoding="utf-8")
    (run_dir / "logs" / f"{name}.stderr.log").write_text(res.stderr, encoding="utf-8")


def evaluate(subject: Subject, test_source: str, *, suite_name: str = "suite",
             split: str = "all", backend: str = "auto", limits: Limits | None = None,
             seed: int = 0, run_dir: Path | None = None, workers: int = 4,
             test_metadata: dict | None = None) -> dict:
    """Evaluate one test suite on one subject and return the summary dict."""
    limits = limits or Limits()
    backend = resolve_backend(backend)
    if run_dir is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        run_dir = Path("runs") / f"{stamp}_{subject.id.replace(':', '-')}_{suite_name}"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "test_suite.py").write_text(test_source, encoding="utf-8")

    def run(source: str) -> SandboxResult:
        return run_pytest(subject.files_for(source), test_source, cover_module=None,
                          backend=backend, limits=limits, seed=seed)

    reference = run_pytest(subject.files_for(subject.source), test_source,
                           cover_module=subject.module_relpath, backend=backend,
                           limits=limits, seed=seed)
    _save_logs(run_dir, "REFERENCE", reference, subject.source)
    valid = sorted(t for t, o in reference.outcomes.items() if o == "passed")
    false_alarms = {t: reference.messages.get(t, o) for t, o in reference.outcomes.items()
                    if o in ("failed", "error")}
    collection_error = not reference.outcomes and reference.returncode not in (0, 5)

    variants: list[Variant] = subject.mutants_for(split)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda v: run(v.source), variants))

    executed = (reference.coverage or {}).get("executed_lines", [])
    mutant_rows = []
    for v, res in zip(variants, results):
        _save_logs(run_dir, v.id, res, v.source)
        killed_by = [t for t in valid if res.outcomes.get(t) in ("failed", "error")]
        # A crash before any test ran (e.g. mutant breaks import) also counts if tests exist.
        crashed = bool(valid) and not res.outcomes and not res.timed_out
        row = {"variant": v.id, "split": v.split, "category": v.category,
               "description": v.description, "killed_by": killed_by,
               "killed": bool(killed_by) or res.timed_out or crashed,
               "timed_out": res.timed_out, "seconds": res.seconds,
               "outcomes": res.outcomes, "messages": res.messages}
        row.update(explain_mutant(row, subject.source, v.source, executed, res.messages))
        mutant_rows.append(row)

    cov = reference.coverage or {}
    summary = {
        "subject": subject.id,
        "suite": suite_name,
        "backend": backend,
        "seed": seed,
        "split": split,
        "limits": asdict(limits),
        "run_dir": str(run_dir),
        "tests_total": len(reference.outcomes),
        "tests_valid": len(valid),
        "collection_error": collection_error,
        "false_alarms": false_alarms,
        "fault_detection_rate": {
            "public": _rate([m for m in mutant_rows if m["split"] == "public"]),
            "holdout": _rate([m for m in mutant_rows if m["split"] == "holdout"]),
            "all": _rate(mutant_rows),
        },
        "killed": {s: sum(m["killed"] for m in mutant_rows if m["split"] == s)
                   for s in ("public", "holdout")},
        "mutants_total": {s: sum(1 for m in mutant_rows if m["split"] == s)
                          for s in ("public", "holdout")},
        "coverage": {"statement": cov.get("statement"), "branch": cov.get("branch"),
                     "executed_lines": executed, "missing_lines": cov.get("missing_lines", [])},
        "runtime_seconds": round(reference.seconds + sum(r.seconds for r in results), 3),
        "reference": {"outcomes": reference.outcomes, "messages": reference.messages,
                      "seconds": reference.seconds, "returncode": reference.returncode},
        "mutants": mutant_rows,
        "tests": assess_tests(valid, mutant_rows, test_metadata),
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def print_report(summary: dict) -> None:
    print(f"\nSubject : {summary['subject']}   suite: {summary['suite']}   backend: {summary['backend']}")
    print(f"Tests   : {summary['tests_total']} total, {summary['tests_valid']} valid on reference")
    if summary["collection_error"]:
        print("!! the test file could not be collected on the reference (see logs/REFERENCE.*)")
    for test, msg in summary["false_alarms"].items():
        print(f"FALSE ALARM {test}: {msg}")
    cov = summary["coverage"]
    print(f"Coverage: statement={cov['statement']}  branch={cov['branch']}")
    print(f"\n{'Variant':<8} {'Split':<8} {'Result':<9} {'#kill':<6} Explanation")
    print("-" * 100)
    for m in summary["mutants"]:
        verdict = "KILLED" if m["killed"] else "survived"
        detail = m["description"] if m["killed"] else f"{m['description']}  [{m['status']}]"
        print(f"{m['variant']:<8} {m['split']:<8} {verdict:<9} {len(m['killed_by']):<6} {detail}")
    fdr = summary["fault_detection_rate"]
    print("-" * 100)
    print(f"Fault detection rate  public={fdr['public']}  holdout={fdr['holdout']}  all={fdr['all']}")
    weak = [t["test"] for t in summary["tests"] if t["verdict"] == "weak"]
    if weak:
        print(f"Weak tests (kill no fault): {len(weak)} of {len(summary['tests'])}: "
              f"{', '.join(weak[:6])}{' ...' if len(weak) > 6 else ''}")
    print(f"Runtime {summary['runtime_seconds']} s   Artifacts: {summary['run_dir']}\n")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Measure how many seeded faults a test file detects.")
    p.add_argument("test_file", type=Path)
    p.add_argument("--subject", default="pricing", help="pricing | mbpp:<task_id>")
    p.add_argument("--split", default="all", choices=["public", "holdout", "all"])
    p.add_argument("--backend", default="auto", choices=["auto", "docker", "local"])
    p.add_argument("--timeout", type=float, default=60.0, help="wall-clock seconds per variant")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args(argv)
    subject = get_subject(args.subject, seed=args.seed)
    summary = evaluate(subject, args.test_file.read_text(encoding="utf-8"),
                       suite_name=args.test_file.stem, split=args.split, backend=args.backend,
                       limits=Limits(timeout=args.timeout), seed=args.seed, workers=args.workers)
    print_report(summary)
    return 1 if summary["false_alarms"] or summary["collection_error"] else 0


if __name__ == "__main__":
    sys.exit(main())
