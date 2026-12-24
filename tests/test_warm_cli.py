# SPDX-License-Identifier: Apache-2.0
"""A command run by the warm CLI server is indistinguishable from a plain one."""

from __future__ import annotations

import ast
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from abicheck.buildsource.redaction import DEFAULT_REDACTION
from abiforge.checkers import warm_cli
from tests._abicheck_subprocess import REPO_ROOT, abicheck_env, abicheck_module_command

pytestmark = pytest.mark.skipif(
    not hasattr(os, "pidfd_open"), reason="the server needs Linux pidfds"
)
PLAIN = abicheck_module_command("abicheck")
CLIENT = [sys.executable, "-S", "-E", str(Path(warm_cli.__file__).resolve())]


@pytest.fixture(scope="module")
def warm_env() -> Iterator[dict[str, str]]:
    outer = os.environ.get(warm_cli.ENV)
    os.environ[warm_cli.ENV] = "1"
    stop = warm_cli.start()
    try:
        yield abicheck_env()
    finally:
        stop()
        if outer is not None:
            os.environ[warm_cli.ENV] = outer


def _run(argv, env, cwd, **kwargs):
    done = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, **kwargs)
    return done.returncode, done.stdout, done.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["--version"],
        ["compare", "--help"],
        ["compare", "missing-old", "missing-new"],
        ["compare", "bad.json", "bad.json"],
        ["no-such-command"],
        [],
    ],
    ids=["version", "help", "usage-error", "bad-input", "unknown", "bare"],
)
def test_output_and_status_match_a_plain_process(args, warm_env, tmp_path) -> None:
    (tmp_path / "bad.json").write_text("{}")
    env = {**warm_env, "COLUMNS": "100"}
    warm = _run([*CLIENT, *args], env, tmp_path)
    assert warm == _run([*PLAIN, *args], env, tmp_path)
    # Not the client's own failure status, and not silent.
    assert warm[0] != 70 and (warm[1] or warm[2])


def test_a_start_up_variable_gets_a_plain_interpreter(warm_env, tmp_path) -> None:
    (tmp_path / "sitecustomize.py").write_text("import os; os._exit(9)")
    argv = [*CLIENT, "--version"]
    changed = {**warm_env, "PYTHONPATH": f"{tmp_path}{os.pathsep}{REPO_ROOT}"}
    assert _run(argv, changed, tmp_path)[0] == 9
    assert _run(argv, warm_env, tmp_path)[0] == 0


@pytest.mark.parametrize(
    "name", ["PYTHONHASHSEED", "LD_PRELOAD", "COVERAGE_PROCESS_START"]
)
def test_start_up_variables_are_compared(name: str) -> None:
    assert warm_cli._start_up({name: "1", "HOME": "/x"}) == {name: "1"}


def test_a_dead_server_falls_back_to_a_plain_process(warm_env, tmp_path) -> None:
    env = {**warm_env, warm_cli.ENV: str(tmp_path / "gone")}
    assert _run([*CLIENT, "--version"], env, tmp_path)[0] == 0


def _descendants_named(marker: str) -> list[int]:
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                if os.readlink(entry / "cwd") == marker:
                    found.append(int(entry.name))
            except OSError:
                continue
    return found


def test_a_killed_client_takes_its_command_with_it(warm_env, tmp_path) -> None:
    fifo = tmp_path / "operand.json"
    os.mkfifo(fifo)
    client = subprocess.Popen(
        [*CLIENT, "compare", str(fifo), str(fifo)],
        env=warm_env,
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 30
    # The client and the command it is waiting for.
    while len(_descendants_named(str(tmp_path))) < 2 and client.poll() is None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    if client.poll() is None:
        client.send_signal(signal.SIGKILL)
    client.wait()
    while _descendants_named(str(tmp_path)):
        assert time.monotonic() < deadline, "the command outlived its client"
        time.sleep(0.01)


def test_command_is_plain_without_a_server(monkeypatch) -> None:
    monkeypatch.delenv(warm_cli.ENV, raising=False)
    assert warm_cli.command("x", Path("y")) == [*PLAIN, "x", "y"]
    monkeypatch.setenv(warm_cli.ENV, "/some/socket")
    assert warm_cli.command("x", Path("y")) == [*CLIENT, "x", "y"]


def _import_time_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """The nodes evaluated when the module is imported: no function bodies."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defaults = [*child.args.defaults, *child.args.kw_defaults]
            roots = [*child.decorator_list, *(d for d in defaults if d is not None)]
        elif isinstance(child, ast.Lambda):
            roots = []
        else:
            roots = [child]
        for root in roots:
            yield root
            yield from _import_time_nodes(root)


def _reads_environment(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        func = ast.unparse(node.func)
        # ``encodekey`` turns a name into bytes; it looks nothing up.
        return ("environ" in func or "getenv" in func) and "encodekey" not in func
    return isinstance(node, ast.Subscript) and "environ" in ast.unparse(node.value)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("X = os.environ.get('A')", True),
        ("X = os.environ['A']", True),
        ("class C:\n    x = os.getenv('A')", True),
        ("def f(x=os.getenv('A')): pass", True),
        ("def f():\n    return os.getenv('A')", False),
        ("f = lambda: os.environ['A']", False),
    ],
)
def test_the_import_time_scan_sees_each_form(source: str, expected: bool) -> None:
    nodes = _import_time_nodes(ast.parse(source))
    assert any(map(_reads_environment, nodes)) is expected


@pytest.mark.repo_scan
def test_no_module_reads_the_environment_at_import() -> None:
    """The server imports once, so such a read would keep the server's value."""
    readers = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in (REPO_ROOT / "abicheck").rglob("*.py")
        if any(
            map(_reads_environment, _import_time_nodes(ast.parse(path.read_bytes())))
        )
    ]
    assert readers == []


_IMPORT_ALL = """
import gettext, os, sys
from abiforge.checkers import warm_cli

root = sys.argv[1] + os.sep
plain = os._Environ.__getitem__
readers = set()

def read(self, key):
    frame = sys._getframe(1)
    # Up to the import that is running: whoever called for the value.
    while frame is not None and "importlib" not in frame.f_code.co_filename:
        name = frame.f_code.co_filename
        if name == gettext.__file__:
            break  # click and argparse name the language of their messages
        if name.startswith(root):
            readers.add(f"{name[len(root):]}:{frame.f_lineno} {key}")
            break
        frame = frame.f_back
    return plain(self, key)

os._Environ.__getitem__ = read
warm_cli._preload()
print("\\n".join(sorted(readers)))
"""


def _import_time_readers(root: Path, env: dict[str, str]) -> list[str]:
    done = subprocess.run(
        [sys.executable, "-c", _IMPORT_ALL, str(root)],
        cwd=root.parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split("\n")[:-1] if done.stdout.strip() else []


def test_importing_every_module_reads_no_environment() -> None:
    """Also through a function call or the standard library."""
    assert _import_time_readers(REPO_ROOT / "abicheck", abicheck_env()) == []


def test_an_indirect_read_at_import_is_seen(tmp_path: Path) -> None:
    package = tmp_path / "abicheck"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "direct.py").write_text("import os\nX = os.environ.get('HOME')\n")
    (package / "called.py").write_text(
        "from pathlib import Path\ndef f():\n    return Path.home()\nX = f()\n"
    )
    (package / "lazy.py").write_text("import os\ndef f():\n    return os.environ\n")
    env = abicheck_env()
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), str(REPO_ROOT)])
    env["PYTHONSAFEPATH"] = "1"
    env["HOME"] = str(tmp_path)
    readers = _import_time_readers(package, env)
    assert readers == ["called.py:3 HOME", "direct.py:2 HOME"]


def test_the_shared_redaction_policy_follows_the_home_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for home in ("/home/first", "/home/second"):
        for name in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(name, home)
        assert DEFAULT_REDACTION.path(f"-I{home}/inc") == "-I~/inc"


def test_each_warm_command_uses_the_cache_its_environment_names(
    tmp_path: Path,
) -> None:
    """The server's own cache directory must not leak into the commands."""
    code = (
        "import os\n"
        "from abicheck.workflows.dump.cache import store\n"
        "for root in ('a', 'b'):\n"
        "    os.environ['XDG_CACHE_HOME'] = root\n"
        "    print(store._entry_dir('').as_posix())\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        env=abicheck_env(),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert done.stdout.split() == ["a/abi_check/snapshots", "b/abi_check/snapshots"]


def test_only_sparse_linux_integration_runs_ask_for_the_server() -> None:
    import _yaml_fast

    jobs = _yaml_fast.safe_load(
        (REPO_ROOT / ".github/workflows/integration.yml").read_text(encoding="utf-8")
    )["jobs"]
    asking = {
        name: step["if"]
        for name, job in jobs.items()
        for step in job["steps"]
        if f"{warm_cli.ENV}=1" in str(step.get("run", ""))
    }
    assert asking == {"integration": "env.ABICHECK_TEST_MATRIX == 'sparse'"}
