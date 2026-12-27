# SPDX-License-Identifier: Apache-2.0
"""Common edits of C data, each beside a sibling edit that breaks a client.

Two oracles, neither of them abicheck: a client built with the old header and
run with the new library, and the same client compiled against the new header.
A client that fails must be a break in every lane; one that runs and compiles
must not be.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        platform.system() != "Linux" or platform.machine() != "x86_64",
        reason="SysV AMD64 clients",
    ),
]


class Case(NamedTuple):
    old: str  # headers
    new: str
    old_code: str
    new_code: str
    client: str  # returns 0 when it works
    runs: bool  # the old client with the new library
    compiles: bool  # the client's source with the new header, without a warning
    #: A lane that states nothing about the edit, and why.
    blind: tuple[str, ...] = ()


_SUM = "int f(struct s *p) { return p->a + p->z; }"
_OPS = "struct s { int (*cb)(E); }; int f(struct s *);"
_RUN = "int f(struct s *p) { int v = 7; return p->cb(&v); }"
_CB = "static int cb(int *p) { return *p; } int main(void) {"

CASES = {
    "reserved_consumed": Case(
        "struct s { int a; int reserved[4]; int z; }; int f(struct s *);",
        "struct s { int a; int limit; int reserved[3]; int z; }; int f(struct s *);",
        _SUM,
        "int f(struct s *p) { return p->a + p->z + p->limit; }",
        "int main(void) { struct s v = {.a = 1, .z = 2}; return f(&v) != 3; }",
        True,
        True,
    ),
    "reserved_overrun": Case(
        "struct s { int a; int reserved[1]; int z; }; int f(struct s *);",
        "struct s { int a; int limit[2]; int z; }; int f(struct s *);",
        _SUM,
        _SUM,
        "int main(void) { struct s v[2] = {{.a = 1, .z = 2}, {.a = 9}};"
        " return f(v) != 3; }",
        False,
        True,
    ),
    "callback_field_gains_const": Case(
        _OPS.replace("E", "int *"),
        _OPS.replace("E", "const int *"),
        _RUN,
        _RUN,
        _CB + " struct s v = {cb}; return f(&v) != 7; }",
        True,
        False,
    ),
    "callback_field_gains_argument": Case(
        _OPS.replace("E", "int *"),
        _OPS.replace("E", "int, const int *"),
        _RUN,
        "int f(struct s *p) { int v = 7; return p->cb(0, &v); }",
        _CB + " struct s v = {cb}; return f(&v) != 7; }",
        False,
        False,
    ),
    "variable_pointee_gains_const": Case(
        "extern int *cur;",
        "extern const int *cur;",
        "static int v = 7; int *cur = &v;",
        "static int v = 7; const int *cur = &v;",
        "int main(void) { int *p = cur; return *p != 7; }",
        True,
        False,
    ),
    "variable_becomes_const": Case(
        "extern int cur;",
        "extern const int cur;",
        "int cur = 7;",
        "const int cur = 7;",
        "int main(void) { volatile int *p = &cur; *p = 8; return *p != 8; }",
        # The executable may hold a writable copy, so built with -fPIE -pie
        # and an indirect access to reach the library's own object.
        False,
        False,
    ),
    "handle_parameter_to_void": Case(
        "typedef struct h h; h *mk(void); int f(h *);",
        "typedef struct h h; h *mk(void); int f(void *);",
        "struct h { int v; } o = {7}; h *mk(void) { return &o; }"
        " int f(h *p) { return p->v; }",
        "struct h { int v; } o = {7}; h *mk(void) { return &o; }"
        " int f(void *p) { return ((h *)p)->v; }",
        "int main(void) { return f(mk()) != 7; }",
        True,
        True,
    ),
    "handle_parameter_to_value": Case(
        "typedef struct h h; h *mk(void); int f(h *);",
        "typedef struct h h; h *mk(void); int f(h **);",
        "struct h { int v; } o = {7}; h *mk(void) { return &o; }"
        " int f(h *p) { return p->v; }",
        "struct h { long v; } o = {0}; h *mk(void) { return &o; }"
        " int f(h **p) { return *p ? 7 : 1; }",
        "int main(void) { return f(mk()) != 7; }",
        False,
        False,
    ),
    "variable_left_the_header": Case(
        "extern int v; int f(void);",
        "int f(void);",
        "int v = 7; int f(void) { return v; }",
        "int v = 7; int f(void) { return v; }",
        "int main(void) { return v != 7 || f() != 7; }",
        True,
        False,
        blind=("debug",),  # the library still defines and describes it
    ),
    "variable_left_the_library": Case(
        "extern int v; int f(void);",
        "int f(void);",
        "int v = 7; int f(void) { return v; }",
        "static int v = 7; int f(void) { return v; }",
        "int main(void) { return v != 7 || f() != 7; }",
        False,
        False,
    ),
    "array_gains_its_bound": Case(
        "extern int tab[];",
        "extern int tab[4];",
        "int tab[4] = {7, 1, 2, 3};",
        "int tab[4] = {7, 1, 2, 3};",
        "int main(void) { return tab[0] != 7 || tab[3] != 3; }",
        True,
        True,
    ),
    "array_loses_its_bound": Case(
        "extern int tab[4];",
        "extern int tab[];",
        "int tab[4] = {7, 1, 2, 3};",
        "int tab[4] = {7, 1, 2, 3};",
        "int main(void) { return sizeof tab != 16; }",
        True,
        False,
    ),
    "array_changes_its_element": Case(
        "extern int tab[];",
        "extern long tab[2];",
        "int tab[4] = {7, 1, 2, 3};",
        "long tab[2] = {7, 1};",
        "int main(void) { return tab[2] != 2; }",
        False,
        True,
    ),
    "alias_gains_alignment": Case(
        "typedef struct { long a, b; } t; int f(t *);",
        "typedef struct { long a, b; } t __attribute__((aligned(64))); int f(t *);",
        "int f(t *p) { return 0; }",
        "int f(t *p) { return ((unsigned long)p & 63) != 0; }",
        "struct { long pad; t v; } __attribute__((aligned(64))) o;"
        " int main(void) { return f(&o.v) || sizeof(o) != 64; }",
        False,
        True,
    ),
    "opaque_definition_published": Case(
        "typedef struct h h; h *mk(void); int f(h *);",
        "typedef struct h { int v; } h; h *mk(void); int f(h *);",
        "struct h { int v; } o = {7}; h *mk(void) { return &o; }"
        " int f(h *p) { return p->v; }",
        "h o = {7}; h *mk(void) { return &o; } int f(h *p) { return p->v; }",
        "int main(void) { return f(mk()) != 7; }",
        True,
        True,
    ),
    "opaque_passed_by_value": Case(
        "typedef struct h h; h *mk(void); int f(h *);",
        "typedef struct h { int v; } h; h *mk(void); int f(h);",
        "struct h { int v; } o = {7}; h *mk(void) { return &o; }"
        " int f(h *p) { return p->v; }",
        "h o = {7}; h *mk(void) { return &o; } int f(h p) { return p.v; }",
        "int main(void) { return f(mk()) != 7; }",
        False,
        False,
    ),
}
#: What a client that runs but does not compile, or compiles, is reported as.
_ACCEPTED = {
    True: {"NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK"},
    False: {"API_BREAK"},
}
#: Compiles, and yet every new build changes: a break by the layout alone.
_LAYOUT = {"reserved_overrun", "alias_gains_alignment"}


def _gcc(root: Path, *args: str) -> int:
    return subprocess.run(["gcc", *args], cwd=root, capture_output=True).returncode


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    base = tmp_path_factory.mktemp("data-edits")
    for name, case in CASES.items():
        root = base / name
        for side, header, code in (
            ("old", case.old, case.old_code),
            ("new", case.new, case.new_code),
        ):
            work = root / side
            work.mkdir(parents=True)
            (work / "api.h").write_text(header + "\n")
            (work / "api.c").write_text(f'#include "api.h"\n{code}\n')
            shared = ("-g", "-O1", "-shared", "-fPIC", "-w", "api.c")
            assert not _gcc(work, *shared, "-o", "libapi.so"), name
            stripped = work / "stripped"
            stripped.mkdir()
            shutil.copy(work / "libapi.so", stripped / "libapi.so")
            subprocess.run(["strip", stripped / "libapi.so"], check=True)
        (root / "client.c").write_text(f'#include "api.h"\n{case.client}\n')
        # No copy relocation, so the client reaches the library's own objects.
        client = ("-w", "-O0", "-fPIC", "-pie", "client.c", "-Lold", "-lapi")
        assert not _gcc(root, "-Iold", *client, "-o", "client"), name
        ran = [
            subprocess.run(
                [root / "client"],
                env={**os.environ, "LD_LIBRARY_PATH": str(root / side)},
                capture_output=True,
            ).returncode
            for side in ("old", "new")
        ]
        assert ran[0] == 0, name
        assert (ran[1] == 0) is case.runs, (name, ran)
        strict = ("-Wall", "-Werror", "-fsyntax-only", "client.c")
        assert (_gcc(root, "-Inew", *strict) == 0) is case.compiles, name
    return {name: base / name for name in CASES}


@pytest.mark.parametrize("lane", ["castxml", "clang", "debug"])
@pytest.mark.parametrize("name", CASES)
def test_the_verdict_is_what_the_client_sees(
    built: dict[str, Path], tmp_path: Path, name: str, lane: str
) -> None:
    from click.testing import CliRunner

    case, root = CASES[name], built[name]
    if lane == "debug":
        args = [root / side / "libapi.so" for side in ("old", "new")]
    else:
        if not shutil.which(lane):
            pytest.skip("missing native frontend")
        args = [root / side / "stripped" / "libapi.so" for side in ("old", "new")]
        for side in ("old", "new"):
            args += ["-H", f"{side}={root / side / 'api.h'}"]
        args += ["--set", "compile.lang=c", "--set", f"compile.frontend={lane}"]
    report = tmp_path / "report.json"
    result = CliRunner().invoke(
        main, ["compare", *map(str, args), "-o", f"json={report}"]
    )
    assert result.exit_code in (0, 2, 4), result.output
    verdict = json.loads(report.read_text())["verdict"]
    if lane in case.blind:
        assert verdict == "NO_CHANGE"
    elif not case.runs or name in _LAYOUT:
        assert verdict == "BREAKING"
    else:
        assert verdict in _ACCEPTED[case.compiles]


def _reserved_bytes_verdicts(tmp_path: Path, pair: str, members, source: str):
    """The verdicts from debug information alone and with headers."""
    from click.testing import CliRunner

    tools = ("gcc", "castxml")
    if not all(map(shutil.which, tools)):
        pytest.skip("missing gcc or castxml")
    for side, member in zip(("old", "new"), members):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text(pair % member + "\n")
        (tmp_path / side / "api.c").write_text(f'#include "api.h"\n{source}\n')
        library = ("-g", "-shared", "-fPIC", "api.c", "-o", "libapi.so")
        assert not _gcc(tmp_path / side, *library)
    verdicts = []
    for headers in (False, True):
        args = [str(tmp_path / side / "libapi.so") for side in ("old", "new")]
        for side in ("old", "new") if headers else ():
            args += ["-H", f"{side}={tmp_path / side / 'api.h'}"]
        report = tmp_path / "report.json"
        language = ["--set", "compile.lang=c"] if headers else []
        CliRunner().invoke(main, ["compare", *args, *language, "-o", f"json={report}"])
        verdicts.append(json.loads(report.read_text())["verdict"])
    return verdicts


@pytest.mark.known_gap_canary
def test_a_field_packed_on_its_own_hides_an_alignment_change_without_headers(
    tmp_path: Path,
) -> None:
    """DWARF is the same with and without the attribute on ``n``."""
    pair = "struct s { int n __attribute__((packed)); %s; }; int f(struct s *);"
    source = "int f(struct s *p) { return p->n; }"
    members = ("char reserved[4]", "int x")
    verdicts = _reserved_bytes_verdicts(tmp_path, pair, members, source)
    assert verdicts == ["COMPATIBLE", "BREAKING"]


@pytest.mark.known_gap_canary
def test_a_record_in_reserved_bytes_is_a_break_without_headers(tmp_path: Path) -> None:
    """Debug information does not say that the library is C, so the nested
    record is not proven to need no construction. The headers prove it."""
    pair = (
        "struct pair { int x, y; }; struct s { int a; %s; int z; }; int f(struct s *);"
    )
    members = ("int reserved[2]", "struct pair p")
    verdicts = _reserved_bytes_verdicts(tmp_path, pair, members, _SUM)
    assert verdicts == ["BREAKING", "COMPATIBLE"]
