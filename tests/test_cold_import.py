# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Every ``abicheck`` module imports when it is the *first* import.

A circular import between a package ``__init__`` and a module outside it only
fails in one import order. ``abicheck.name_classification`` imports
``abicheck.model.execution_cache``, which runs ``abicheck/model/__init__``,
which loaded ``model`` modules that bound ``name_classification``'s names at
import time -- so ``import abicheck.name_classification`` (and three modules
that import it before ``model``) failed with a circular ``ImportError``, while
the test suite, whose earlier modules always imported ``abicheck.model``
first, never saw it.

The invariant is stated over the whole package, not the one module that
broke: each module is imported in its own process, in which nothing of the
package is loaded yet, so it is the first import. The oracle is the interpreter itself
(the import succeeds or it does not), and ``test_the_check_detects_the_cycle``
proves the same checker rejects a minimal package with the exact
``__init__``-cycle shape, so a green run cannot mean the check ran nothing.
"""

from __future__ import annotations

import json
import os
import pkgutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.repo_scan,
    pytest.mark.skipif(not hasattr(os, "fork"), reason="imports in forks"),
]

ROOT = Path(__file__).resolve().parent.parent


#: Reads ``{"package": ..., "modules": [...], "jobs": n}`` and prints
#: ``{module: last line of the error}``. Each import runs in a fork of a process
#: that has loaded what the package needs from outside itself, and nothing of the
#: package but the packages around the module, which Python imports before it in
#: any case: its order inside the package is that of a fresh interpreter, without
#: paying for click, pyelftools and ``abicheck/__init__`` every time.
_COLD_IMPORTS = """
import importlib, json, os, sys, tempfile, traceback

job = json.load(sys.stdin)
package, modules = job["package"], job["modules"]

def ours(name):
    return name == package or name.startswith(package + ".")

def child(work):
    out = tempfile.TemporaryFile("w+")
    pid = os.fork()
    if pid == 0:
        code = 1
        try:
            work(out)
            code = 0
        except BaseException:
            traceback.print_exc(file=out)
        out.flush()
        os._exit(code)
    return pid, out

def load_all(out):
    for name in modules:
        try:
            importlib.import_module(name)
        except Exception:
            pass
    json.dump([name for name in sys.modules if not ours(name)], out)

def read(out):
    out.seek(0)
    return out.read()

pid, out = child(load_all)
# A module that exits or dies ends the list; without it the check is only slower.
for name in [] if os.waitpid(pid, 0)[1] else json.loads(read(out)):
    try:
        importlib.import_module(name)
    except Exception:
        pass
loaded = sorted(filter(ours, sys.modules))
if loaded:
    raise SystemExit("already imported: " + ", ".join(loaded))

def fork_each(waiting, work):
    # {key: (failed, output)} of `work`, in a process of its own per key
    done, running = {}, {}
    while waiting or running:
        while waiting and len(running) < job["jobs"]:
            key = waiting.pop()
            pid, out = child(lambda out: work(key, out))
            running[pid] = key, out
        pid, status = os.wait()
        key, out = running.pop(pid)
        done[key] = status, read(out)
        out.close()
    return done

siblings = {}
for name in modules:
    siblings.setdefault(name.rpartition(".")[0], []).append(name)

def import_siblings(parent, out):
    try:
        importlib.import_module(parent)
    except Exception:
        # No retry: it could pass on what the failed import left loaded.
        json.dump(dict.fromkeys(siblings[parent], traceback.format_exc()), out)
        return
    done = fork_each(siblings[parent], lambda name, _out: importlib.import_module(name))
    json.dump({name: text for name, (failed, text) in done.items() if failed}, out)

failures = {}
for parent in list(siblings):
    failed, text = fork_each([parent], import_siblings)[parent]
    if failed:  # the parent exits or dies on import
        error = text.strip() or "import of " + parent + " ended with status " + str(failed)
        text = json.dumps(dict.fromkeys(siblings[parent], error))
    for name, error in json.loads(text).items():
        lines = error.strip().splitlines()
        failures[name] = lines[-1] if lines else "no message"
print(json.dumps(failures))
"""


def _cold_import_failures(
    modules: list[str], *, cwd: Path, pythonpath: str | None = None
) -> dict[str, str]:
    """``{module: last error line}`` for every module that fails to import
    before any other module of its package."""
    env = dict(os.environ)
    if pythonpath is not None:
        env["PYTHONPATH"] = pythonpath
    job = {
        "package": modules[0].partition(".")[0],
        "modules": modules,
        "jobs": os.cpu_count() or 2,
    }
    proc = subprocess.run(
        [sys.executable, "-c", _COLD_IMPORTS],
        cwd=cwd,
        env=env,
        input=json.dumps(job),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-3000:]
    failures: dict[str, str] = json.loads(proc.stdout.splitlines()[-1])
    return failures


def _abicheck_modules() -> list[str]:
    import abicheck

    return sorted(
        info.name for info in pkgutil.walk_packages(abicheck.__path__, "abicheck.")
    )


def test_every_module_imports_first_in_a_fresh_interpreter(tmp_path: Path) -> None:
    modules = _abicheck_modules()
    # Vacuity guard: the walk must actually have found the package.
    assert len(modules) > 500, len(modules)
    # cwd outside the checkout, so the installed/editable package is what
    # resolves -- the same way a user's `import abicheck.x` does.
    failures = _cold_import_failures(modules, cwd=tmp_path)
    assert not failures, failures


def test_the_check_detects_the_cycle(tmp_path: Path) -> None:
    """Negative control: the ``__init__``-cycle shape that broke
    ``name_classification`` -- a leaf outside the package that imports a
    package submodule, while the package's ``__init__`` binds the leaf's
    names at import -- must be reported for the leaf, and only for it."""
    pkg = tmp_path / "pkg"
    (pkg / "inner").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "leaf.py").write_text(
        "from .inner.helper import decorate\n\n@decorate\ndef f():\n    return 1\n"
    )
    (pkg / "inner" / "__init__.py").write_text("from ..leaf import f\n")
    (pkg / "inner" / "helper.py").write_text("def decorate(fn):\n    return fn\n")
    failures = _cold_import_failures(
        ["pkg.leaf", "pkg.inner", "pkg.inner.helper"],
        cwd=tmp_path,
        pythonpath=str(tmp_path),
    )
    assert set(failures) == {"pkg.leaf"}, failures
    assert "circular import" in failures["pkg.leaf"], failures


def test_a_package_that_fails_fails_each_of_its_modules(tmp_path: Path) -> None:
    """A second import of ``pkg.sub`` would pass here, on the ``pkg.other`` that
    the first one left loaded, and hide what a user sees."""
    pkg = tmp_path / "pkg"
    (pkg / "sub").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "other.py").write_text("X = 1\nfrom pkg.sub import Y\n")
    (pkg / "sub" / "__init__.py").write_text("from pkg.other import X\nY = 1\n")
    (pkg / "sub" / "part.py").write_text("")
    modules = ["pkg.other", "pkg.sub", "pkg.sub.part"]
    expected = {
        name
        for name in modules
        if subprocess.run(
            [sys.executable, "-c", f"import {name}"],
            cwd=tmp_path,
            capture_output=True,
            check=False,
        ).returncode
    }
    assert {"pkg.sub", "pkg.sub.part"} <= expected
    failures = _cold_import_failures(modules, cwd=tmp_path, pythonpath=str(tmp_path))
    assert set(failures) == expected, failures


@pytest.mark.parametrize("end", ["raise SystemExit(3)", "import os; os.abort()"])
def test_a_package_that_exits_is_reported_by_module(tmp_path: Path, end: str) -> None:
    for name, source in {"bad": end, "good": ""}.items():
        (tmp_path / "pkg" / name).mkdir(parents=True)
        (tmp_path / "pkg" / name / "__init__.py").write_text(source)
        (tmp_path / "pkg" / name / "part.py").write_text("")
    (tmp_path / "pkg" / "__init__.py").write_text("")
    failures = _cold_import_failures(
        ["pkg.bad.part", "pkg.good.part"], cwd=tmp_path, pythonpath=str(tmp_path)
    )
    assert set(failures) == {"pkg.bad.part"}
    assert failures["pkg.bad.part"]
