from __future__ import annotations

import ast
import json
import random
import re
import urllib.request
import warnings
from dataclasses import dataclass
from pathlib import Path

MBPP_RAW_URL = (
    "https://raw.githubusercontent.com/google-research/google-research/master/mbpp/mbpp.jsonl"
)

_IO_OR_RANDOM_TOKENS = (
    "open(",
    "input(",
    "random.",
    "randint(",
    "randrange(",
    "choice(",
    "shuffle(",
    "sample(",
    "seed(",
    "requests.",
    "urllib.",
    "socket.",
    "os.system",
    "subprocess.",
)


@dataclass
class MbppTask:
    task_id: int
    prompt: str
    code: str
    normalized_code: str
    function_name: str
    signature: str
    spec: str
    test_list: list[str]
    test_setup_code: str


def _extract_function_info(code: str) -> tuple[str, str]:
    tree = ast.parse(code)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            sig = ast.unparse(ast.arguments(
                posonlyargs=node.args.posonlyargs,
                args=node.args.args,
                vararg=node.args.vararg,
                kwonlyargs=node.args.kwonlyargs,
                kw_defaults=node.args.kw_defaults,
                kwarg=node.args.kwarg,
                defaults=node.args.defaults,
            ))
            return node.name, f"def {node.name}({sig}):"
    raise ValueError("No top-level FunctionDef found in MBPP task code")


def _extract_func_from_asserts(test_list: list[str], fallback_name: str) -> str:
    for stmt in test_list:
        match = re.search(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", stmt)
        if match and match.group(1) not in {"assert", "set", "tuple", "list", "dict", "len", "abs", "round", "isinstance", "pytest"}:
            return match.group(1)
    return fallback_name


def _is_eligible_task(row: dict) -> bool:
    task_id = int(row.get("task_id", -1))
    if not (11 <= task_id <= 510):
        return False
    setup_code = (row.get("test_setup_code") or "").strip()
    if setup_code:
        return False
    code = row.get("code") or ""
    tests = row.get("test_list") or []
    if not code.strip() or not tests:
        return False
    combined = code + "\n" + "\n".join(str(t) for t in tests)
    return not any(token in combined for token in _IO_OR_RANDOM_TOKENS)


def ensure_mbpp_dataset(cache_dir: Path = Path("data/raw")) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / "mbpp.jsonl"
    if not target.exists():
        req = urllib.request.Request(MBPP_RAW_URL, headers={"User-Agent": "TestSmith/0.1"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            target.write_bytes(resp.read())
    return target


def load_mbpp_tasks(cache_dir: Path = Path("data/raw")) -> list[MbppTask]:
    jsonl_path = ensure_mbpp_dataset(cache_dir)
    tasks: list[MbppTask] = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if not _is_eligible_task(row):
            continue
        code = row["code"]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            norm_code = ast.unparse(ast.parse(code)) + "\n"
        fn_name, signature = _extract_function_info(norm_code)
        test_list = [str(t).strip() for t in row["test_list"] if str(t).strip()]
        fn_name = _extract_func_from_asserts(test_list, fn_name)
        prompt = str(row.get("text") or row.get("prompt") or "").strip()
        spec = f"{prompt}\n\nSignature:\n{signature}"
        tasks.append(
            MbppTask(
                task_id=int(row["task_id"]),
                prompt=prompt,
                code=code,
                normalized_code=norm_code,
                function_name=fn_name,
                signature=signature,
                spec=spec,
                test_list=test_list,
                test_setup_code="",
            )
        )
    tasks.sort(key=lambda t: t.task_id)
    return tasks


def sample_tasks(
    n: int = 6,
    *,
    seed: int = 0,
    cache_dir: Path = Path("data/raw"),
) -> list[MbppTask]:
    pool = load_mbpp_tasks(cache_dir)
    rng = random.Random(seed)
    chosen = rng.sample(pool, k=min(n, len(pool)))
    chosen.sort(key=lambda t: t.task_id)
    return chosen


def render_baseline_tests(task: MbppTask) -> str:
    lines = [
        f'"""Human baseline tests for MBPP task {task.task_id} ({task.function_name})."""',
        "from __future__ import annotations",
        "",
        f"from testsmith.targets.mbpp_{task.task_id} import {task.function_name}",
        "",
    ]
    for idx, assertion in enumerate(task.test_list, start=1):
        lines.append(f"def test_mbpp_{task.task_id}_case_{idx}():")
        lines.append(f"    {assertion}")
        lines.append("")
    return "\n".join(lines)

def subject_for_task(
    task_id: int,
    *,
    seed: int = 0,
    max_mutants: int = 12,
    cache_dir: Path = Path("data/raw"),
):
    from testsmith.ast_mutator import generate_mutants
    from testsmith.subjects import Subject, Variant

    tasks = {t.task_id: t for t in load_mbpp_tasks(cache_dir)}
    if task_id not in tasks:
        raise KeyError(f"MBPP task {task_id} not found or not eligible")
    task = tasks[task_id]
    mset = generate_mutants(task.normalized_code, seed=seed, max_mutants=max_mutants)
    variants = [
        Variant(
            id=m.id,
            split=m.split,
            category=m.category,
            description=m.description,
            source=m.source,
        )
        for m in mset.mutants
    ]
    return Subject(
        id=f"mbpp:{task.task_id}",
        title=f"MBPP {task.task_id}: {task.function_name}",
        spec=task.spec,
        source=mset.normalized_source,
        module_relpath=f"testsmith/targets/mbpp_{task.task_id}.py",
        import_line=f"from testsmith.targets.mbpp_{task.task_id} import {task.function_name}",
        entry_point=task.function_name,
        mutants=variants,
        human_tests=render_baseline_tests(task),
        support_files={"testsmith/__init__.py": "", "testsmith/targets/__init__.py": ""},
    )
