"""Restricted, disposable execution of untrusted pytest files.

Two backends share one interface (:func:`run_pytest`):

``docker`` (preferred, real isolation)
    A fresh container per run: ``--network none``, read-only root FS, non-root
    user, all capabilities dropped, memory / CPU / PID limits, removed after use.
    Build the image once with ``docker build -t testsmith-sandbox sandbox/``.

``local`` (fallback, best effort)
    A child process in a fresh temp directory with a scrubbed environment,
    POSIX rlimits (CPU seconds, address space, file size), a wall-clock timeout
    and a ``sitecustomize`` hook that disables ``socket`` connections. Good for
    development and CI; not a security boundary against hostile code.

Every run optionally collects statement + branch coverage for one module and
returns per-test outcomes parsed from JUnit XML.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

DOCKER_IMAGE = os.environ.get("TESTSMITH_SANDBOX_IMAGE", "testsmith-sandbox:latest")

_DRIVER = r'''
import json, sys
COVER = {cover!r}
TEST = {test!r}
cov = None
if COVER:
    import coverage
    cov = coverage.Coverage(branch=True, include=["*/" + COVER], data_file=None)
    cov.start()
import pytest
rc = pytest.main(["-q", "-p", "no:cacheprovider", "-p", "no:cov", "-p", "no:anyio", "-p", "no:asyncio", "--junitxml=_junit.xml", TEST])
if cov is not None:
    cov.stop()
    try:
        cov.json_report(outfile="_coverage.json")
    except Exception as exc:  # e.g. module never imported
        json.dump({{"error": str(exc)}}, open("_coverage.json", "w"))
sys.exit(int(rc))
'''

_NETGUARD = '''
"""Injected by TestSmith: block outbound network in the local sandbox."""
import socket as _s
_orig_getaddrinfo = _s.getaddrinfo
def _blocked(*args, **kwargs):
    raise OSError("network access is disabled inside the TestSmith sandbox")
def _guarded_getaddrinfo(host, *args, **kwargs):
    if host in ("localhost", "127.0.0.1", "::1"):
        return _orig_getaddrinfo(host, *args, **kwargs)
    _blocked(host, *args, **kwargs)
_s.socket.connect = _blocked
_s.socket.connect_ex = _blocked
_s.socket.sendto = _blocked
_s.create_connection = _blocked
_s.getaddrinfo = _guarded_getaddrinfo
'''


@dataclass
class Limits:
    timeout: float = 60.0        # wall clock seconds per run
    cpu_seconds: int = 20
    memory_mb: int = 1024
    file_size_mb: int = 50


@dataclass
class SandboxResult:
    backend: str
    outcomes: dict[str, str] = field(default_factory=dict)   # test id -> passed|failed|error|skipped
    messages: dict[str, str] = field(default_factory=dict)   # test id -> first line of failure
    returncode: int | None = None
    timed_out: bool = False
    seconds: float = 0.0
    stdout: str = ""
    stderr: str = ""
    coverage: dict | None = None


def docker_available(image: str = DOCKER_IMAGE) -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        ok = subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=15)
        return ok.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def resolve_backend(backend: str) -> str:
    if backend == "auto":
        return "docker" if docker_available() else "local"
    if backend not in ("docker", "local"):
        raise ValueError(f"unknown sandbox backend {backend!r}")
    return backend


def _parse_junit(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    outcomes: dict[str, str] = {}
    messages: dict[str, str] = {}
    if not path.exists():
        return outcomes, messages
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return outcomes, messages
    for case in root.iter("testcase"):
        name = case.get("name", "?")
        for tag, label in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
            node = case.find(tag)
            if node is not None:
                outcomes[name] = label
                if label != "skipped":
                    msg = (node.get("message") or node.text or "").strip().splitlines()
                    messages[name] = (msg[0] if msg else label)[:300]
                break
        else:
            outcomes[name] = "passed"
    return outcomes, messages


def _rlimits(limits: Limits):
    def apply() -> None:  # executed in the child process
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds))
        mem = limits.memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        fsize = limits.file_size_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
        os.setsid()  # own process group so a timeout kills grandchildren too
    return apply


def _decode(value) -> str:
    if value is None:
        return ""
    return value.decode(errors="replace") if isinstance(value, bytes) else value


def run_pytest(files: dict[str, str], test_source: str, *, test_name: str = "test_generated.py",
               cover_module: str | None = None, backend: str = "auto",
               limits: Limits | None = None, seed: int = 0) -> SandboxResult:
    """Write ``files`` + the test into a fresh directory and run pytest there.

    ``files`` maps relative paths (e.g. ``"testsmith/targets/pricing.py"``) to
    source text. ``cover_module`` is the relative path to measure coverage for.
    """
    limits = limits or Limits()
    backend = resolve_backend(backend)
    with tempfile.TemporaryDirectory(prefix="testsmith_sbx_") as tmp:
        root = Path(tmp)
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (root / test_name).write_text(test_source, encoding="utf-8")
        (root / "_ts_driver.py").write_text(_DRIVER.format(cover=cover_module, test=test_name))
        result = SandboxResult(backend=backend)
        start = time.perf_counter()
        if backend == "local":
            (root / "sitecustomize.py").write_text(_NETGUARD)
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "PYTHONPATH": str(root),
                "PYTHONHASHSEED": str(seed),
                "PYTHONDONTWRITEBYTECODE": "1",
                "HOME": str(root),
                "NO_PROXY": "*", "no_proxy": "*", "SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"),
            }
            proc = subprocess.Popen(
                [sys.executable, "_ts_driver.py"], cwd=root, env=env, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                preexec_fn=_rlimits(limits) if os.name == "posix" else None,
            )
            try:
                out, err = proc.communicate(timeout=limits.timeout)
            except subprocess.TimeoutExpired:
                result.timed_out = True
                try:
                    os.killpg(proc.pid, 9) if os.name == "posix" else proc.kill()
                except OSError:
                    proc.kill()
                out, err = proc.communicate()
            result.returncode = proc.returncode
        else:
            os.chmod(root, 0o777)
            for p in root.rglob("*"):
                os.chmod(p, 0o777 if p.is_dir() else 0o666)
            name = f"testsmith-{uuid.uuid4().hex[:12]}"
            cmd = [
                "docker", "run", "--rm", "--name", name,
                "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,size=64m",
                "--memory", f"{limits.memory_mb}m", "--memory-swap", f"{limits.memory_mb}m",
                "--cpus", "1", "--pids-limit", "128", "--ulimit", f"cpu={limits.cpu_seconds}",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--user", "65534:65534",
                "-e", "PYTHONPATH=/work", "-e", "PYTHONDONTWRITEBYTECODE=1",
                "-e", f"PYTHONHASHSEED={seed}", "-e", "HOME=/tmp",
                "-v", f"{root}:/work:rw", "-w", "/work",
                DOCKER_IMAGE, "python", "_ts_driver.py",
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=limits.timeout)
                out, err, result.returncode = proc.stdout, proc.stderr, proc.returncode
            except subprocess.TimeoutExpired as exc:
                result.timed_out = True
                subprocess.run(["docker", "kill", name], capture_output=True)
                out, err = _decode(exc.stdout), _decode(exc.stderr)
        result.seconds = round(time.perf_counter() - start, 3)
        result.stdout, result.stderr = _decode(out), _decode(err)
        result.outcomes, result.messages = _parse_junit(root / "_junit.xml")
        cov_path = root / "_coverage.json"
        if cover_module and cov_path.exists():
            import json
            result.coverage = _summarise_coverage(json.loads(cov_path.read_text()))
    return result


def _summarise_coverage(raw: dict) -> dict:
    if "error" in raw or not raw.get("files"):
        return {"statement": 0.0, "branch": 0.0, "executed_lines": [], "missing_lines": [],
                "error": raw.get("error", "module not measured")}
    data = next(iter(raw["files"].values()))
    s = data["summary"]
    statements = s.get("num_statements", 0)
    branches = s.get("num_branches", 0)
    return {
        "statement": round(s.get("covered_lines", 0) / statements, 3) if statements else 1.0,
        "branch": round(s.get("covered_branches", 0) / branches, 3) if branches else 1.0,
        "executed_lines": data.get("executed_lines", []),
        "missing_lines": data.get("missing_lines", []),
        "missing_branches": data.get("missing_branches", []),
    }
