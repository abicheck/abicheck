# SPDX-License-Identifier: Apache-2.0
"""Judge every change of a member function's qualifiers and definition.

All pairs of ``const``, ``static``, reference and ``noexcept`` qualifiers, with
the definition in the library or in the header on each side, as members of a
class and of an explicitly instantiated template. The oracle is the toolchain.
A client makes the call that needs the most of the old declaration (a ``const``
object, a temporary, no object). It is built against the old header as a program
and as a plug-in, and run with the new library. Loaded behind the library, the
plug-in's own copy of an inline member gives way to an export of the same name.
The call, and a pointer to the member, are compiled again against the new header.
"""

from __future__ import annotations

import itertools
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import compute_verdict
from abicheck.compile_context import CompileContext
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
]

#: The text before and after the declarator, and the object of the call.
_QUALIFIERS = {
    "none": ("", "", "K()."),
    "static": ("static ", "", "K::"),
    "const": ("", " const", "std::declval<const K>()."),
    "lvalue": ("", " &", "std::declval<K &>()."),
    "const lvalue": ("", " const &", "std::declval<const K>()."),
    "rvalue": ("", " &&", "K()."),
    "noexcept": ("", " noexcept", "K()."),
}
_PLACES = ("library", "header")
_ORDER = ["NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK", "API_BREAK", "BREAKING"]


class Edit(NamedTuple):
    old: tuple[str, str]
    new: tuple[str, str]


class Measured(NamedTuple):
    root: Path
    #: Whether both old clients still get their answer, by edit.
    keeps: list[bool]
    #: The calls and the addresses that no longer compile.
    calls: set[int]
    addresses: set[int]


_SIDES = list(itertools.product(_QUALIFIERS, _PLACES))
EDITS = [
    Edit(old, new) for old, new in itertools.product(_SIDES, repeat=2) if old != new
]


def _text(at: int, side: tuple[str, str], template: bool) -> tuple[str, str]:
    """One class, and its definition in the library."""
    before, after, _ = _QUALIFIERS[side[0]]
    head = "template <class T> " if template else ""
    scope = f"k{at}q<T>" if template else f"k{at}q"
    body = "{ return v + 1; }"
    inline = side[1] == "header"
    declared = f"{before}int f(int v){after}{' ' + body if inline else ';'}"
    text = f"{head}class k{at}q {{ public: k{at}q() {{}} {declared} int seed; }};"
    defined = "" if inline else f"{head}int {scope}::f(int v){after} {body}\n"
    if template:
        # A member with its body in the header is still exported with its class.
        text += f"\nextern template class k{at}q<int>;"
        defined += f"template class k{at}q<int>;"
    return text, defined


def _call(at: int, side: tuple[str, str], template: bool) -> str:
    owner = f"k{at}q<int>" if template else f"k{at}q"
    call = _QUALIFIERS[side[0]][2]
    # std::declval has no definition; make the object instead.
    call = call.replace("std::declval<const K>()", "static_cast<const K &&>(K())")
    call = call.replace("std::declval<K &>()", "object<K>()")
    return f"{call.replace('K', owner)}f(3)"


_CLIENT = '#include "api.h"\n' + (
    "template <class T> T &object() { static T value; return value; }\n"
)


def _address(at: int, side: tuple[str, str], template: bool) -> str:
    """A pointer to the member with the type the old header gives it."""
    owner = f"k{at}q<int>" if template else f"k{at}q"
    before, after, _ = _QUALIFIERS[side[0]]
    kind = "*" if before else f"{owner}::*"
    return f"object<int ({kind})(int){after}>() = &{owner}::f, 0"


def _rejected(root: Path, side: str, calls: list[str]) -> set[int]:
    """The expressions that do not compile, by position."""
    lines = [f"int use{at}() {{ return {call}; }}" for at, call in enumerate(calls)]
    source = _CLIENT + "\n".join(lines) + "\n"
    run = subprocess.run(
        ["g++", "-w", "-fsyntax-only", "-fmax-errors=0", f"-I{root / side}"]
        + ["-xc++", "-"],
        input=source,
        text=True,
        capture_output=True,
    )
    first = _CLIENT.count("\n") + 1
    return {
        int(line) - first
        for line in re.findall(r"<stdin>:(\d+):\d+: error", run.stderr)
    }


@pytest.fixture(scope="module", params=["class", "template"])
def measured(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Measured:
    """Both releases as their clients see them."""
    if not shutil.which("g++"):
        pytest.skip("needs g++")
    template = request.param == "template"
    root = tmp_path_factory.mktemp(request.param)
    for name in ("old", "new"):
        (root / name).mkdir()
        parts = [
            _text(at, getattr(edit, name), template) for at, edit in enumerate(EDITS)
        ]
        header = "\n".join(part[0] for part in parts)
        (root / name / "api.h").write_text(f"#pragma once\n{header}\n")
        source = "\n".join(part[1] for part in parts)
        subprocess.run(
            ["g++", "-O0", "-w", "-shared", "-fPIC", f"-I{root / name}", "-xc++", "-"]
            + ["-o", root / name / "libx.so", "-Wl,-soname,libx.so"],
            input=f'#include "api.h"\n{source}\n',
            text=True,
            check=True,
        )
    calls = [_call(at, edit.old, template) for at, edit in enumerate(EDITS)]
    addresses = [_address(at, edit.old, template) for at, edit in enumerate(EDITS)]
    assert not _rejected(root, "old", calls + addresses)
    cases = "\n".join(
        f"case {at}: return {call} != 4;" for at, call in enumerate(calls)
    )
    client = f"{_CLIENT}int run(int at) {{ switch (at) {{\n{cases}\n}} return 9; }}\n"
    main = 'int run(int);\nextern "C" int atoi(const char *);\nint main(int, char **a) { return run(atoi(a[1])); }\n'
    gxx = ["g++", "-O0", "-w", f"-I{root / 'old'}", f"-L{root / 'old'}", f"-L{root}"]
    libraries = ["-Wl,--no-as-needed", "-lx", "-Wl,-z,lazy"]
    for source, arguments in (
        (client, ["-shared", "-fPIC", "-xc++", "-", "-o", root / "libplugin.so"]),
        (client + main, ["-xc++", "-", *libraries, "-o", root / "program"]),
        (main, ["-xc++", "-", *libraries, "-lplugin", "-o", root / "host"]),
    ):
        subprocess.run([*gxx, *arguments], input=source, text=True, check=True)

    def works(at: int, side: str) -> bool:
        path = {"LD_LIBRARY_PATH": f"{root / side}:{root}"}
        return not any(
            subprocess.run(
                [root / client, str(at)], env=path, capture_output=True
            ).returncode
            for client in ("program", "host")
        )

    assert all(works(at, "old") for at in range(len(EDITS)))
    return Measured(
        root,
        [works(at, "new") for at in range(len(EDITS))],
        _rejected(root, "new", calls),
        _rejected(root, "new", addresses),
    )


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_qualifier_or_placement_change_is_judged_as_its_client_measures(
    measured: Measured, backend: str
) -> None:
    if not shutil.which(backend) or not shutil.which("clang++"):
        pytest.skip(f"needs {backend}")
    root = measured.root
    compiler = "clang++" if backend == "clang" else "g++"
    old, new = (
        run_dump(
            root / side / "libx.so",
            "elf",
            [root / side / "api.h"],
            version=side,
            lang="c++",
            lang_explicit=True,
            frontend=backend,
            compile=CompileContext(gcc_path=compiler, frontend=backend),
            public_headers=[root / side / "api.h"],
        )
        for side in ("old", "new")
    )
    found: dict[int, list] = {}
    for change in compare(old, new).changes:
        if change.kind.value == "soname_bump_recommended":
            continue
        owners = {int(at) for at in re.findall(r"k(\d+)q", f"{change.symbol} {change}")}
        assert len(owners) == 1, change
        found.setdefault(owners.pop(), []).append(change)
    wrong = {}
    for at, edit in enumerate(EDITS):
        changes = found.get(at, [])
        verdict = compute_verdict(changes).value if changes else "NO_CHANGE"
        if not measured.keeps[at]:
            allowed = ["BREAKING"]
        elif at in measured.calls:
            allowed = ["API_BREAK"]
        else:
            allowed = _ORDER[: 4 if at in measured.addresses else 3]
        if verdict not in allowed:
            kinds = sorted(change.kind.value for change in changes)
            wrong[edit] = (allowed, verdict, kinds)
    assert not wrong, "\n".join(f"{edit}: {got}" for edit, got in wrong.items())
