import json
from testsmith.mbpp import load_mbpp_tasks, render_baseline_tests, sample_tasks


def test_load_and_sample_mbpp_tasks(tmp_path):
    rows = [
        {
            "task_id": 5,
            "text": "Excluded prompt split",
            "code": "def f(x): return x + 1",
            "test_list": ["assert f(1) == 2"],
            "test_setup_code": "",
        },
        {
            "task_id": 12,
            "text": "Double a number",
            "code": "def double_it(x):\n    return x * 2\n",
            "test_list": ["assert double_it(2) == 4", "assert double_it(0) == 0"],
            "test_setup_code": "",
        },
        {
            "task_id": 15,
            "text": "With setup code skipped",
            "code": "def setup_fn(x):\n    return x\n",
            "test_list": ["assert setup_fn(1) == 1"],
            "test_setup_code": "import math",
        },
    ]
    jsonl = tmp_path / "mbpp.jsonl"
    jsonl.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")

    tasks = load_mbpp_tasks(tmp_path)
    assert [t.task_id for t in tasks] == [12]
    assert tasks[0].function_name == "double_it"

    sampled = sample_tasks(n=1, seed=0, cache_dir=tmp_path)
    assert len(sampled) == 1
    rendered = render_baseline_tests(sampled[0])
    assert "def test_mbpp_12_case_1():" in rendered
