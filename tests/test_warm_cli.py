# SPDX-License-Identifier: Apache-2.0
"""A command run by the warm CLI server is indistinguishable from a plain one."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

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


@pytest.mark.parametrize("shadow", ["abicheck.py", "abicheck/__init__.py", None])
def test_a_package_in_the_working_directory_wins(shadow, warm_env, tmp_path) -> None:
    """``python -m`` looks there first; the server has already imported ours."""
    if shadow:
        module = tmp_path / shadow
        module.parent.mkdir(exist_ok=True)
        module.write_text("print('shadow')")
        (module.parent / "__main__.py").write_text("print('shadow')")
    else:
        (tmp_path / "abicheck").mkdir()  # no package: the installed one wins
    warm = _run([*CLIENT, "--version"], warm_env, tmp_path)
    assert warm == _run([*PLAIN, "--version"], warm_env, tmp_path)
    assert (b"shadow" in warm[1]) == bool(shadow)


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
    assert warm_cli._start_up({name: "1", "PATH": "/x"}) == {name: "1"}


def test_a_dead_server_falls_back_to_a_plain_process(warm_env, tmp_path) -> None:
    env = {**warm_env, warm_cli.ENV: str(tmp_path / "gone")}
    assert _run([*CLIENT, "--version"], env, tmp_path)[0] == 0


def _servers(env: dict[str, str]) -> set[str]:
    path = Path(env[warm_cli.ENV])
    return {
        entry.name
        for entry in path.parent.iterdir()
        if entry.name.startswith(f"{path.name}-") and entry.is_socket()
    }


def test_a_repeated_start_up_environment_gets_its_own_server(tmp_path) -> None:
    outer = os.environ.get(warm_cli.ENV)
    os.environ[warm_cli.ENV] = "1"
    stop = warm_cli.start()
    try:
        env = abicheck_env()
        changed = {**env, "LC_ALL": "C"}
        (tmp_path / "bad.json").write_text("{}")
        argv = ["compare", "bad.json", "bad.json"]
        plain = _run([*PLAIN, *argv], changed, tmp_path)
        assert _run([*CLIENT, *argv], changed, tmp_path) == plain
        assert not _servers(env), "one command is not worth a server"
        own = warm_cli._socket_for(env[warm_cli.ENV], warm_cli._start_up(changed))
        deadline = time.monotonic() + 60
        while not Path(own).is_socket():
            assert _run([*CLIENT, *argv], changed, tmp_path) == plain
            assert time.monotonic() < deadline, "no server for a repeated environment"
        assert _servers(env) == {Path(own).name}
        # Served there, not by falling back: the first server is gone.
        os.unlink(env[warm_cli.ENV])
        assert _run([*CLIENT, *argv], changed, tmp_path) == plain
        assert _served_by(own, changed, tmp_path)
        assert not _served_by(own, {**env, "HOME": "/other"}, tmp_path)
    finally:
        stop()
        if outer is not None:
            os.environ[warm_cli.ENV] = outer
    assert not Path(own).exists()
    with pytest.raises(OSError):
        _connect(own)


def _served_by(path: str, env: dict[str, str], cwd: Path) -> bool:
    """Whether a server, and not a fallback, runs *env*'s commands: a client
    whose interpreter cannot start another one still gets its answer."""
    code = (
        "import sys, runpy; client, sys.executable = sys.argv[1], '/nonexistent'; "
        "sys.argv = [client, '--version']; runpy.run_path(client, run_name='__main__')"
    )
    assert Path(path).is_socket()
    return _run([sys.executable, "-S", "-E", "-c", code, CLIENT[-1]], env, cwd)[0] == 0


def _connect(path: str) -> None:
    import socket

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(path)


def test_only_a_few_environments_get_a_server(tmp_path, monkeypatch) -> None:
    started: list[str] = []
    monkeypatch.setattr(
        warm_cli.os, "execve", lambda _exe, argv, _env: started.append(argv[-1])
    )
    path = str(tmp_path / "s")
    homes = [{"HOME": f"/{i}"} for i in range(warm_cli._MAX_EXTRA + 3)]
    for env in homes:
        warm_cli._become_server(path, env)
    assert started == []
    for _ in range(3):
        for env in homes:
            warm_cli._become_server(path, env)
    assert started == [
        warm_cli._socket_for(path, env) for env in homes[: warm_cli._MAX_EXTRA]
    ]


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


#: Prints each variable a package reads while the server preloads, whichever
#: helper or library makes the read. Interpreter startup and mutation-test
#: instrumentation read their own environment independently of the preload.
_RECORD_PRELOAD_READS = """
import os, sys
from abiforge.checkers import warm_cli

read, names = type(os.environ).__getitem__, set()

def record(self, name):
    frame = sys._getframe(1)
    while frame:
        module = frame.f_globals.get("__name__", "").partition(".")[0]
        if module in {"importlib", "mutmut"}:
            break
        if module not in sys.stdlib_module_names and module != "abiforge":
            names.add(name)
        frame = frame.f_back
    return read(self, name)

type(os.environ).__getitem__ = record
if EXTRA:
    for module, key in (("somepackage", "XDG_CACHE_HOME"),
                        ("mutmut.mutation.trampoline", "MUTANT_UNDER_TEST"),
                        ("mutmut.mutation.trampoline", "MUTMUT_DEPENDENCY_DEPTH")):
        exec(compile("def f(): return os.environ.get(key)\\nf()", "x", "exec"),
             {"__name__": module, "os": os, "key": key})
warm_cli._preload()
print(*sorted(names))
"""


def _preload_reads(tmp_path: Path, *, extra: bool = False) -> set[str]:
    code = _RECORD_PRELOAD_READS.replace("EXTRA", str(extra))
    env = abicheck_env()
    # Locale lookup stops at the first populated variable. Exercise the LANG
    # path consistently even on runners that set LC_ALL or LC_CTYPE.
    env.pop("LC_ALL", None)
    env.pop("LC_CTYPE", None)
    env["LANG"] = "C.UTF-8"
    status, out, err = _run([sys.executable, "-c", code], env, tmp_path)
    assert status == 0, err
    return set(out.decode().split())


def test_the_preload_reads_only_variables_that_are_compared(tmp_path) -> None:
    """The server keeps such a value, so a command with another one is plain."""
    names = _preload_reads(tmp_path)
    assert {"HOME", "LANG"} <= names, "the recorder sees nothing"
    assert set(warm_cli._start_up(dict.fromkeys(names, ""))) == names


def test_the_recorder_distinguishes_checker_reads_from_mutation_instrumentation(
    tmp_path,
) -> None:
    names = _preload_reads(tmp_path, extra=True)
    assert "XDG_CACHE_HOME" in names
    assert "MUTANT_UNDER_TEST" not in names
    assert "MUTMUT_DEPENDENCY_DEPTH" not in names


def test_each_command_uses_its_own_cache_directory(warm_env, tmp_path) -> None:
    """The server's cache directory is not the one its commands use."""
    source = tmp_path / "a.c"
    source.write_text("int f(void) { return 0; }\n")
    library = tmp_path / "liba.so"
    try:
        subprocess.run(["gcc", "-shared", "-fPIC", "-o", library, source], check=True)
    except FileNotFoundError:
        pytest.skip("needs gcc")
    for name in ("one", "two"):
        env = {**warm_env, "XDG_CACHE_HOME": str(tmp_path / name)}
        env["ABICHECK_PERSISTENT_CACHE"] = "1"
        for hit in (False, True):
            status, out, err = _run([*CLIENT, "dump", str(library)], env, tmp_path)
            assert status == 0, err
            assert (b"cache hit" in out + err) is hit
        assert (tmp_path / name / "abi_check" / "snapshots").is_dir()


def test_the_suite_loads_without_abiforge() -> None:
    """The wheel smoke lane has no repository root on ``sys.path``."""
    code = (
        "import sys, pytest; sys.modules['abiforge'] = None; "
        "sys.exit(pytest.main(['--collect-only', '-q', '--import-mode=importlib', "
        "'-o', 'pythonpath=', 'tests/test_cli_root_surface.py']))"
    )
    env = {k: v for k, v in abicheck_env().items() if k != warm_cli.ENV}
    status, out, err = _run([sys.executable, "-P", "-c", code], env, REPO_ROOT)
    assert status == 0, out.decode() + err.decode()


@pytest.mark.parametrize(
    ("workflow", "job", "condition"),
    [
        ("integration.yml", "integration", "env.ABICHECK_TEST_MATRIX == 'sparse'"),
        (
            "ci.yml",
            "unit-tests",
            "github.event_name == 'pull_request' && "
            "!contains(github.event.pull_request.labels.*.name, 'ci:full')",
        ),
    ],
)
def test_only_ordinary_pull_request_runs_ask_for_the_server(
    workflow: str, job: str, condition: str
) -> None:
    import _yaml_fast

    jobs = _yaml_fast.safe_load(
        (REPO_ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8")
    )["jobs"]
    asking = {
        name: step["if"]
        for name, spec in jobs.items()
        for step in spec["steps"]
        if f"{warm_cli.ENV}=1" in str(step.get("run", ""))
    }
    assert asking == {job: condition}
