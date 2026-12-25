"""A first constructor ends aggregate initialization, and only that is reported.

Oracle: the compiler. For each set of members added to a class without
constructors, g++ says which brace initializers of the old class still
compile. The finding is expected exactly when the class can still be made with
no arguments (else its lost default constructor is the finding) and one of
those initializers is rejected.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_types import Verdict
from abicheck.model.change_catalog.kinds import ChangeKind

#: case -> members added to ``struct S { int a; int b; }``
_ADDED = {
    "Default": "{0}();",
    "DefaultAndFull": "{0}(); {0}(int, int);",
    "AllDefaulted": "{0}(int = 0, int = 0);",
    "OneDefaulted": "{0}(int = 0);",
    "EveryCount": "{0}(); {0}(int); {0}(int, int);",
    "ExplicitFull": "{0}(); explicit {0}(int, int = 0);",
    "List": "{0}(); {0}(std::initializer_list<int>);",
    "Template": "{0}(); template <class... A> {0}(A...);",
    "Private": "{0}(); private: {0}(int, int); public:",
    "Defaulted": "{0}() = default;",
    "Destructor": "~{0}();",
    "Method": "int sum() const;",
    "Assignment": "{0} &operator=(const {0} &);",
}
_OLD = "struct {0} {{ int a; int b; }};"
_HEADER = "#pragma once\n#include <initializer_list>\nnamespace n {{\n{0}\n}}\n"


def _write(root: Path, classes: list[str], source: str = "") -> tuple[Path, Path]:
    root.mkdir()
    uses = [f"int use_{name}(const {name} &s);" for name in _ADDED]
    (root / "api.h").write_text(_HEADER.format("\n".join(classes + uses)))
    bodies = [f"int use_{name}(const {name} &s) {{ return s.a; }}" for name in _ADDED]
    (root / "api.cpp").write_text(
        '#include "api.h"\nnamespace n {\n' + "\n".join(bodies) + source + "\n}\n"
    )
    subprocess.run(
        ["g++", "-std=c++17", "-shared", "-fPIC", "-w", "-o", "liba.so", "api.cpp"],
        cwd=root,
        check=True,
    )
    return root / "liba.so", root / "api.h"


def _compiles(root: Path, name: str, initializer: str) -> bool:
    code = f'#include "api.h"\nvoid f() {{ n::{name} s{initializer}; (void)s; }}\n'
    done = subprocess.run(
        ["g++", "-std=c++17", "-w", "-fsyntax-only", "-I", str(root), "-xc++", "-"],
        input=code.encode(),
        capture_output=True,
    )
    return done.returncode == 0


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_the_finding_follows_the_compiler(tmp_path: Path, backend: str) -> None:
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    old = _write(tmp_path / "old", [_OLD.format(name) for name in _ADDED])
    new = _write(
        tmp_path / "new",
        [
            f"struct {name} {{ {members.format(name)} int a; int b; }};"
            for name, members in _ADDED.items()
        ],
    )
    result = compare(
        *(
            dump(
                so, headers=[h], public_headers=[h], version="1", header_backend=backend
            )
            for so, h in (old, new)
        )
    )
    assert result.verdict is not Verdict.NO_CHANGE
    reported = {
        name
        for name in _ADDED
        for change in result.changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
        and change.symbol.startswith(f"n::{name}::{{")
    }
    forms = (" = {1}", " = {1, 2}")
    for name in _ADDED:
        assert all(_compiles(tmp_path / "old", name, form) for form in forms)
    root = tmp_path / "new"
    rejected = {
        name
        for name in _ADDED
        if _compiles(root, name, "")
        and not all(_compiles(root, name, form) for form in forms)
    }
    assert {"Default", "OneDefaulted", "Private"} <= rejected
    assert reported == rejected


@pytest.mark.integration
@pytest.mark.known_gap_canary
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_an_inline_default_constructor_is_not_reported(
    tmp_path: Path, backend: str
) -> None:
    """The gap: ``S() {}`` and ``S() = default`` look the same in a snapshot."""
    from abicheck.dumper import dump

    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    old = _write(tmp_path / "old", [_OLD.format(name) for name in _ADDED])
    new = _write(
        tmp_path / "new",
        [f"struct {name} {{ {name}() {{}} int a; int b; }};" for name in _ADDED],
    )
    assert _compiles(tmp_path / "old", "Default", " = {1, 2}")
    assert not _compiles(tmp_path / "new", "Default", " = {1, 2}")
    result = compare(
        *(
            dump(
                so, headers=[h], public_headers=[h], version="1", header_backend=backend
            )
            for so, h in (old, new)
        )
    )
    assert result.verdict in {Verdict.NO_CHANGE, Verdict.COMPATIBLE}
