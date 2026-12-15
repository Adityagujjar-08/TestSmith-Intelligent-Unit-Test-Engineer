from testsmith.explain import assess_tests, changed_lines


def test_changed_lines_single_edit():
    ref = "a = 1\nb = 2\nc = 3\n"
    assert changed_lines(ref, "a = 1\nb = 5\nc = 3\n") == [2]


def test_assess_tests_verdicts():
    mutants = [{"variant": "M1", "killed_by": ["t1", "t2"]}, {"variant": "M2", "killed_by": ["t1"]}]
    rows = {r["test"]: r["verdict"] for r in assess_tests(["t1", "t2", "t3"], mutants)}
    assert rows == {"t1": "unique", "t2": "redundant", "t3": "weak"}
