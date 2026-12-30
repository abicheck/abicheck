# SPDX-License-Identifier: Apache-2.0
"""Run ``python -m abicheck`` as a fresh process without paying its imports again.

Importing the CLI takes most of a small ``abicheck`` run, and the integration
lanes start it thousands of times. A server process imports it once and forks a
child per command. The child gets the caller's arguments, working directory,
environment and standard streams, starts with no state from another command, and
its exit status becomes the client's. So a caller still spawns one process per
command and sees the same result.

``ABICHECK_WARM_CLI=1`` asks ``tests/conftest.py`` for a server, and the variable
then holds its socket. Pull request lanes set it; every other run, the weekly full
one included, starts a plain interpreter. A command whose environment sets a
variable that is read at interpreter start also starts one, the first time. If
the same start-up environment comes back (many witnesses run under ``LC_ALL=C``),
it gets a server of its own, started in that environment.

This file is run by path with ``-S -E`` as the client, so the client part
imports only light standard modules.
"""

from __future__ import annotations

import os
import sys

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable

ENV = "ABICHECK_WARM_CLI"
#: Prefixes of the variables that are read before a command starts: by the
#: interpreter, or by a module at import (the locale and terminal, by click and
#: rich_click; ``HOME``, by the default redaction policy). ``tests/test_warm_cli.py`` records every read the
#: preload makes and fails for one that is missing here.
_START_UP = (
    "PYTHON",
    "COVERAGE",
    "COV_CORE",
    "LD_",
    "MALLOC",
    "HOME",
    "LANG",
    "LC_",
    "TERMINAL_WIDTH",
    "FORCE_COLOR",
    "PY_COLORS",
    "GITHUB_ACTIONS",
)


def command(*args: str | os.PathLike[str]) -> list[str]:
    """The argv that runs ``abicheck`` with *args*, warm when a server is running."""
    texts = [str(arg) for arg in args]
    if os.environ.get(ENV):
        return [sys.executable, "-S", "-E", os.path.abspath(__file__), *texts]
    return [sys.executable, "-m", "abicheck", *texts]


def _start_up(env: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in env.items() if key.startswith(_START_UP)}


#: Start-up environments, beyond the first, that may have a server at a time.
_MAX_EXTRA = 3


def _socket_for(path: str, start_up: dict[str, str]) -> str:
    """Where the server for *start_up* listens, next to the first one's *path*."""
    import hashlib

    text = "\0".join(f"{key}={value}" for key, value in sorted(start_up.items()))
    digest = hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()
    return f"{path}-{digest[:16]}"


# --- client -----------------------------------------------------------------


def _shadowed(cwd: str) -> bool:
    """Whether ``python -m abicheck`` run in *cwd* finds another ``abicheck``
    there than the one the server imported."""
    package = os.path.join(cwd, "abicheck")
    ours = os.path.join(os.path.dirname(__file__), "..", "..", "abicheck")
    return os.path.exists(f"{package}.py") or (
        os.path.exists(os.path.join(package, "__init__.py"))
        and os.path.realpath(package) != os.path.realpath(ours)
    )


def _client(args: list[str]) -> int:
    import json
    import socket

    def plain() -> int:
        argv = [sys.executable, "-m", "abicheck", *args]
        os.execv(sys.executable, argv)  # nosec B606

    env = dict(os.environ)
    request = {
        "args": args,
        "cwd": os.getcwd(),
        "env": env,
        "umask": os.umask(0),
    }
    os.umask(request["umask"])
    if _shadowed(request["cwd"]):
        return plain()
    try:
        # A closed standard stream cannot be passed on.
        for fd in (0, 1, 2):
            os.fstat(fd)
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.connect(_socket_for(env[ENV], _start_up(env)))
        except OSError:
            connection.connect(env[ENV])
    except (KeyError, OSError):
        return plain()
    payload = json.dumps(request).encode("utf-8", "surrogateescape")
    socket.send_fds(connection, [len(payload).to_bytes(8, "big")], [0, 1, 2])
    connection.sendall(payload)
    reply = connection.recv(16)
    if reply == b"plain":
        return plain()
    if not reply:
        sys.stderr.write("abicheck warm CLI server closed the connection\n")
        return 70
    status = int(reply)
    if status < 0:
        import signal

        signal.signal(-status, signal.SIG_DFL)
        os.kill(os.getpid(), -status)
    return status


# --- server -----------------------------------------------------------------


def _preload() -> None:
    """Import every module a command may load lazily."""
    import gc
    import importlib
    import pkgutil

    import abicheck

    for module in pkgutil.walk_packages(abicheck.__path__, "abicheck."):
        if module.name.endswith("__main__"):
            continue
        try:
            importlib.import_module(module.name)
        except ImportError:
            # An optional dependency is missing; the command reports it if used.
            continue
    # Keep the collector from touching, and so copying, the shared pages.
    gc.collect()
    gc.freeze()


def _run(request: dict, fds: list[int]) -> None:
    """Become the requested command; never returns."""
    import runpy

    os.setsid()
    for target, fd in enumerate(fds):
        os.dup2(fd, target)
    for fd in fds:
        if fd > 2:
            os.close(fd)
    os.chdir(request["cwd"])
    os.umask(request["umask"])
    os.environ.clear()
    os.environ.update(request["env"])
    del os.environ[ENV]
    sys.argv = ["abicheck", *request["args"]]
    # ``python -m`` puts the working directory first on the import path.
    sys.path.insert(0, request["cwd"])
    code = 1
    try:
        runpy.run_module("abicheck", run_name="__main__", alter_sys=True)
        code = 0
    except SystemExit as exc:
        if exc.code is None:
            code = 0
        elif isinstance(exc.code, int):
            code = exc.code & 0xFF
        else:
            print(exc.code, file=sys.stderr)
    except BaseException:
        import traceback

        traceback.print_exc()
    finally:
        # Run what a normal exit runs: thread joins, atexit handlers, flushes.
        import atexit
        import threading

        threading._shutdown()  # type: ignore[attr-defined]
        atexit._run_exitfuncs()
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except (OSError, ValueError):
                code = code or 120
        os._exit(code)


def _receive(connection) -> tuple[dict, list[int]] | None:
    import json
    import socket

    header, fds, _flags, _address = socket.recv_fds(connection, 8, 3)
    if len(header) < 8 or len(fds) != 3:
        return None
    left = int.from_bytes(header, "big")
    parts = []
    while left:
        part = connection.recv(min(left, 1 << 20))
        if not part:
            return None
        parts.append(part)
        left -= len(part)
    return json.loads(b"".join(parts).decode("utf-8", "surrogateescape")), fds


def _become_server(path: str, env: dict[str, str]) -> None:
    """Turn this process into the server for *env*'s start-up variables, unless
    they are new here, already served, or one environment too many."""
    import glob

    def first(name: str) -> bool:
        try:
            os.close(os.open(name, os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            return False
        return True

    own = _socket_for(path, _start_up(env))
    # Once is not a pattern: a test that sets its own HOME never comes back.
    if first(f"{own}.seen") or len(glob.glob(f"{path}-*.server")) >= _MAX_EXTRA:
        return
    if first(f"{own}.server"):
        module = "abiforge.checkers.warm_cli"
        # Replace the worker with this interpreter and pass the environment directly.
        args = [sys.executable, "-m", module, "--serve", own]
        os.execve(sys.executable, args, env)  # nosec B606


def _serve_one(connection, path: str, start_up: dict[str, str]) -> None:
    """Supervise one command: forward its status, or kill it with its client."""
    import select
    import signal

    received = _receive(connection)
    if received is None:
        return
    request, fds = received
    if _start_up(request["env"]) != start_up:
        connection.sendall(b"plain")
        connection.close()
        for fd in fds:
            os.close(fd)
        _become_server(path, request["env"])
        return
    pid = os.fork()
    if pid == 0:
        connection.close()
        _run(request, fds)
    for fd in fds:
        os.close(fd)
    child = os.pidfd_open(pid)
    ready, _, _ = select.select([child, connection], [], [])
    if child not in ready:
        # The client was killed, for example by a caller's timeout.
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            os.kill(pid, signal.SIGKILL)
    _, status = os.waitpid(pid, 0)
    try:
        connection.sendall(str(os.waitstatus_to_exitcode(status)).encode())
    except OSError:
        pass


def _serve(path: str) -> None:
    import signal
    import socket

    start_up = _start_up(dict(os.environ))
    _preload()
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen(128)
    # The kernel reaps the supervisors.
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    print("ready", flush=True)
    while True:
        connection, _ = listener.accept()
        if os.fork() == 0:
            signal.signal(signal.SIGCHLD, signal.SIG_DFL)
            listener.close()
            _serve_one(connection, path, start_up)
            os._exit(0)
        connection.close()


def start() -> Callable[[], None]:
    """Start a server when ``ABICHECK_WARM_CLI=1`` asks; returns what stops it."""
    import shutil
    import signal
    import subprocess
    import tempfile

    if os.environ.get(ENV) != "1":
        return lambda: None
    del os.environ[ENV]
    if not hasattr(os, "pidfd_open"):  # Linux only
        return lambda: None
    directory = tempfile.mkdtemp(prefix="abicheck-warm-")
    path = os.path.join(directory, "s")
    server = subprocess.Popen(
        [sys.executable, "-m", "abiforge.checkers.warm_cli", "--serve", path],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
        # A process group of its own, which the extra servers join.
        start_new_session=True,
    )

    def stop() -> None:
        os.environ.pop(ENV, None)
        try:
            os.killpg(server.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        server.communicate()
        shutil.rmtree(directory, ignore_errors=True)

    assert server.stdout is not None
    if server.stdout.readline() != "ready\n":
        stop()
        raise RuntimeError("the warm abicheck CLI server did not start")
    os.environ[ENV] = path
    return stop


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        _serve(sys.argv[2])
    else:
        sys.exit(_client(sys.argv[1:]))
