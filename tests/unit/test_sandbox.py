"""The local sandbox must isolate, limit and report correctly."""
import pytest

from testsmith.sandbox import Limits, run_pytest

MODULE = {"mod.py": "def add(a, b):\n    if a > 0:\n        return a + b\n    return b + a\n"}


def test_outcomes_and_coverage():
    tests = ("from mod import add\n"
             "def test_ok():\n    assert add(1, 2) == 3\n"
             "def test_bad():\n    assert add(1, 2) == 4\n")
    res = run_pytest(MODULE, tests, cover_module="mod.py", backend="local")
    assert res.outcomes == {"test_ok": "passed", "test_bad": "failed"}
    assert "assert" in res.messages["test_bad"]
    assert 0 < res.coverage["statement"] < 1          # the a <= 0 branch is never run
    assert res.coverage["branch"] < 1


def test_network_is_blocked():
    tests = ("import socket, pytest\n"
             "def test_net():\n"
             "    with pytest.raises(OSError, match='disabled'):\n"
             "        socket.create_connection(('example.com', 80), timeout=2)\n")
    res = run_pytest(MODULE, tests, backend="local")
    assert res.outcomes == {"test_net": "passed"}


def test_infinite_loop_is_stopped():
    tests = "def test_hang():\n    while True:\n        pass\n"
    res = run_pytest(MODULE, tests, backend="local", limits=Limits(timeout=5, cpu_seconds=2))
    assert res.seconds < 10
    assert res.outcomes.get("test_hang") != "passed"


def test_files_do_not_leak_between_runs(tmp_path):
    writer = "def test_w():\n    open('leak.txt', 'w').write('x')\n"
    reader = "import os\ndef test_r():\n    assert not os.path.exists('leak.txt')\n"
    run_pytest(MODULE, writer, backend="local")
    assert run_pytest(MODULE, reader, backend="local").outcomes == {"test_r": "passed"}


@pytest.mark.parametrize("backend", ["nope"])
def test_unknown_backend(backend):
    with pytest.raises(ValueError):
        run_pytest(MODULE, "", backend=backend)


def test_memory_hog_is_contained():
    tests = "def test_hog():\n    data = bytearray(3 * 1024 ** 3)\n    assert data\n"
    res = run_pytest(MODULE, tests, backend="local", limits=Limits(timeout=20, memory_mb=512))
    assert res.outcomes.get("test_hog") in ("failed", "error")
    assert "MemoryError" in res.messages.get("test_hog", "")


def test_environment_is_scrubbed(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-should-not-leak")
    tests = "import os\ndef test_env():\n    assert 'ANTHROPIC_API_KEY' not in os.environ\n"
    assert run_pytest(MODULE, tests, backend="local").outcomes == {"test_env": "passed"}
