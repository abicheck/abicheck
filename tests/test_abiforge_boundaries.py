"""abiforge stays a standalone tool: its import boundaries, checked on the AST.

abiforge is meant to move to its own repository and to evaluate other ABI
checkers, so three rules hold for every module under ``abiforge/``:

* it never imports ``tests`` (the tests consume abiforge, not the reverse);
* it never imports ``pytest`` (test glue lives in ``tests/_abiforge_pytest.py``);
* only ``abiforge/checkers/`` imports ``abicheck`` (the checker under test is
  reached through its adapter).

Imports inside string literals (the regression-test template in
``abiforge/run/cells.py``) are text, not imports, so the check reads the AST.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "abiforge"
MODULES = sorted(ROOT.rglob("*.py"))


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def _checker_targets(path: Path) -> set[str]:
    """The ``abiforge.checkers.*`` modules *path* imports, relative imports resolved.

    ``from abiforge.checkers import x`` counts as ``abiforge.checkers.x``; a
    relative import (``from ..checkers.abicheck import y``) resolves against the
    file's own package, so it cannot slip past the rule.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = list(path.relative_to(ROOT.parent).parts[:-1])
    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                module = ".".join([*base, *(node.module or "").split(".")])
            else:
                module = node.module or ""
            # ``from abiforge.checkers import x`` names the submodule x; any
            # other ``from m import name`` reads the module m.
            if module == "abiforge.checkers":
                names = [f"{module}.{a.name}" for a in node.names]
            else:
                names = [module]
        else:
            continue
        for name in names:
            if name == "abiforge.checkers" or name.startswith("abiforge.checkers."):
                targets.add(name)
    return {t for t in targets if t != "abiforge.checkers"}


def _rel(path: Path) -> str:
    return path.relative_to(ROOT.parent).as_posix()


def test_the_package_has_modules() -> None:
    # A wrong ROOT would make every rule below vacuously true.
    assert len(MODULES) > 20, MODULES


@pytest.mark.parametrize("path", MODULES, ids=_rel)
def test_abiforge_never_imports_tests_or_pytest(path: Path) -> None:
    assert not _imported_roots(path) & {"tests", "pytest"}, _rel(path)


@pytest.mark.parametrize("path", MODULES, ids=_rel)
def test_only_checker_adapters_import_abicheck(path: Path) -> None:
    in_adapters = path.parent == ROOT / "checkers"
    assert in_adapters or "abicheck" not in _imported_roots(path), _rel(path)


def test_the_rules_see_a_real_import() -> None:
    """The AST walk reports imports at any depth and ignores string literals."""
    sample = Path(__file__).with_name("_abiforge_boundary_sample.tmp")
    sample.write_text(
        'TEXT = "import pytest"\n'
        "def f():\n"
        "    from abicheck.checker import compare\n"
        "    import tests.x\n",
        encoding="utf-8",
    )
    try:
        assert _imported_roots(sample) == {"abicheck", "tests"}
    finally:
        sample.unlink()


#: The taxonomy facts ``model/`` and ``operators/`` may read from the checker
#: catalog. Anything else from ``checkers/`` (verdicts, snapshots) must come
#: through the ``Checker`` seam, which the core never imports.
TAXONOMY_SEAM = "abiforge.checkers.kind_catalog"
CORE_DIRS = {"model", "operators"}


@pytest.mark.parametrize(
    "path",
    [p for p in MODULES if p.relative_to(ROOT).parts[0] in CORE_DIRS],
    ids=_rel,
)
def test_model_and_operators_import_only_the_kind_catalog(path: Path) -> None:
    assert _checker_targets(path) <= {TAXONOMY_SEAM}, _rel(path)


def test_the_checker_seam_rules_see_relative_imports() -> None:
    """Relative and ``from abiforge.checkers import x`` forms are caught too."""
    sample = ROOT / "model" / "_boundary_sample.tmp"
    sample.write_text(
        "from ..checkers.abicheck import judged\n"
        "from abiforge.checkers import abicheck as c\n"
        "from abiforge.checkers import kind_catalog\n",
        encoding="utf-8",
    )
    try:
        assert _checker_targets(sample) == {
            "abiforge.checkers.abicheck",
            "abiforge.checkers.kind_catalog",
        }
    finally:
        sample.unlink()


def test_the_checker_protocol_is_implemented_by_the_adapter() -> None:
    from abiforge.checkers.abicheck import CHECKER
    from abiforge.checkers.protocol import Checker

    assert isinstance(CHECKER, Checker)


def test_pytest_glue_spells_abiforge_env_names() -> None:
    """The glue spells the variables without importing abiforge; they must match."""
    from abiforge.run import toolchains
    from tests import _abiforge_pytest as glue

    assert glue.TOOLCHAIN_ENV == toolchains.TOOLCHAIN_ENV
    assert glue.CONSUMER_TOOLCHAIN_ENV == toolchains.CONSUMER_TOOLCHAIN_ENV


def test_registering_the_options_needs_no_abiforge() -> None:
    """The wheel smoke lane runs conftest without abiforge importable."""
    tree = ast.parse(
        (Path(__file__).with_name("_abiforge_pytest.py")).read_text(encoding="utf-8")
    )
    top_level = {
        (n.module or "").split(".")[0]
        for n in tree.body
        if isinstance(n, ast.ImportFrom)
    } | {
        a.name.split(".")[0]
        for n in tree.body
        if isinstance(n, ast.Import)
        for a in n.names
    }
    assert "abiforge" not in top_level


def test_a_session_starts_and_spawns_without_abiforge(tmp_path: Path) -> None:
    """The wheel smoke lane loads the real conftest, and its tests run the CLI."""
    (tmp_path / "no_abiforge.py").write_text(
        "import sys\nsys.modules['abiforge'] = None\n"
    )
    probe = tmp_path / "test_probe.py"
    probe.write_text(
        "import sys\n"
        "from tests._abicheck_subprocess import abicheck_command\n"
        "def test_probe():\n"
        "    assert sys.modules['abiforge'] is None\n"
        "    assert abicheck_command('x') == [sys.executable, '-m', 'abicheck', 'x']\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST", "COV"))}
    env.pop("ABICHECK_WARM_CLI", None)
    env.pop("ABICHECK_MIN_EXECUTED", None)  # a floor for the outer session
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), str(ROOT.parent)])
    argv = "-m pytest -q -p no_abiforge -p no:cacheprovider -c pyproject.toml".split()
    argv += ["--rootdir", ".", "--confcutdir", ".", "-p", "tests.conftest"]
    ran = subprocess.run(
        [sys.executable, *argv, str(probe)],
        cwd=ROOT.parent,
        env=env,
        capture_output=True,
        text=True,
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
