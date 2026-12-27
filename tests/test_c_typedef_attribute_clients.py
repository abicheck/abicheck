# SPDX-License-Identifier: Apache-2.0
"""A typedef respelling reads as compatible only if an old client still works.

The oracle is a client built with the old header and run with the new library.
A typedef can carry an attribute that no header frontend records (``aligned``
lets the library use aligned moves on the caller's buffer), and a typedef named
``bool`` is not ``_Bool``. Every case that breaks the client must be a break in
the public CLI, from live libraries and from stored snapshots.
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
    old: str
    new: str
    library: str
    client: str
    works: bool


_REC = "struct s { long a[4]; };\n"
_AS = _REC + "typedef struct s as __attribute__((aligned(16)));\n"
#: Two buffers with the alignment of ``long`` and no more.
_BUFFERS = (
    "_Alignas(16) char m[128]; struct s *x = (void *)(m + 8),"
    " *y = (void *)(m + 72); x->a[0] = 5; {call}; return y->a[0] != 5;"
)
_COPY = "void f({t} d, {t} p) {{ *d = *p; }}"
_PAIR = "void f({t}, {t});"


def _aligned(old: str, new: str, library: str, call: str) -> Case:
    return Case(_REC + old, _AS + new, library, _BUFFERS.format(call=call), False)


_BOOL = "typedef int bool;\n"
CASES = {
    "pointer": _aligned(
        _PAIR.format(t="struct s *"),
        _PAIR.format(t="as *"),
        _COPY.format(t="as *"),
        "f(y, x)",
    ),
    "typedef_chain": _aligned(
        _PAIR.format(t="struct s *"),
        "typedef as bs;\n" + _PAIR.format(t="bs *"),
        _COPY.format(t="bs *"),
        "f(y, x)",
    ),
    "pointer_alias": _aligned(
        _PAIR.format(t="struct s *"),
        "typedef as *ap;\n" + _PAIR.format(t="ap"),
        _COPY.format(t="ap"),
        "f(y, x)",
    ),
    "double_pointer": _aligned(
        _PAIR.format(t="struct s **"),
        _PAIR.format(t="as **"),
        "void f(as **d, as **p) { **d = **p; }",
        "f(&y, &x)",
    ),
    "array_of_pointers": _aligned(
        "void f(struct s *v[2]);",
        "void f(as *v[2]);",
        "void f(as *v[2]) { *v[0] = *v[1]; }",
        "struct s *v[2] = {y, x}; f(v)",
    ),
    "field": _aligned(
        "struct k { struct s *d, *p; }; void f(struct k *);",
        "struct k { as *d, *p; }; void f(struct k *);",
        "void f(struct k *k) { *k->d = *k->p; }",
        "struct k k = {y, x}; f(&k)",
    ),
    "variable": _aligned(
        "extern struct s *d, *p; void f(void);",
        "extern as *d, *p; void f(void);",
        "as *d, *p; void f(void) { *d = *p; }",
        "d = y; p = x; f()",
    ),
    "array_alias": Case(
        "void f(long (*)[2], long (*)[2]);",
        "typedef long row[2] __attribute__((aligned(16)));\nvoid f(row *, row *);",
        "typedef struct { row r; } w;\nvoid f(row *d, row *p) { *(w *)d = *(w *)p; }",
        "_Alignas(16) char m[64]; long (*x)[2] = (void *)(m + 8),"
        " (*y)[2] = (void *)(m + 40); (*x)[0] = 5; f(y, x); return (*y)[0] != 5;",
        False,
    ),
    "bool_result": Case(
        _BOOL + "bool f(int);",
        _BOOL + "_Bool f(int);",
        "_Bool f(int x) { return x; }",
        "return f(2) != 2;",
        False,
    ),
    "bool_pointer": Case(
        _BOOL + "void f(bool *);",
        "#include <stdbool.h>\nvoid f(bool *);",
        "void f(bool *p) { *p = 1; }",
        "int v = 0x100; f(&v); return v != 1;",
        False,
    ),
    "bool_array": Case(
        _BOOL + "extern bool v[4]; int f(void);",
        "extern _Bool v[4]; int f(void);",
        "_Bool v[4]; int f(void) { return v[1]; }",
        "v[1] = 1; return f() != 1;",
        False,
    ),
    "opaque_record_alias": Case(
        "struct o; void f(struct o *, struct o *);",
        "struct o; typedef struct o h __attribute__((aligned(16))); void f(h *, h *);",
        "struct o { long a[4]; }; void f(h *d, h *p) { *d = *p; }",
        "_Alignas(16) char m[96] = {0}; f((void *)(m + 8), (void *)(m + 56)); return 0;",
        False,
    ),
    # Controls: the alias is the slot's own type, or names nothing alignable.
    "record_pointer_alias": Case(
        _REC + _PAIR.format(t="struct s *"),
        _REC + "typedef struct s *sp;\n" + _PAIR.format(t="sp"),
        _COPY.format(t="sp"),
        _BUFFERS.format(call="f(y, x)"),
        True,
    ),
    "opaque_record_pointer_alias": Case(
        "struct o; int f(struct o *);",
        "struct o; typedef struct o *h; int f(h);",
        "int f(h p) { return p != 0; }",
        "return f((void *)8) != 1;",
        True,
    ),
    "stdbool": Case(
        "_Bool f(_Bool *);",
        "#include <stdbool.h>\nbool f(bool *);",
        "bool f(bool *p) { return *p; }",
        "_Bool b = 1; return f(&b) != 1;",
        True,
    ),
}


#: The old library is the same source without the aliases of the new header.
_PLAIN = ("-Das=struct s", "-Dbs=struct s", "-Dap=struct s *", "-Dsp=struct s *")
_OLD_LIBRARY = {
    "array_alias": "void f(long (*d)[2], long (*p)[2]) { (*d)[0] = (*p)[0]; }",
    "bool_result": "bool f(int x) { return x; }",
    "bool_array": "bool v[4]; int f(void) { return v[1]; }",
    "opaque_record_alias": "struct o { long a[4]; };"
    " void f(struct o *d, struct o *p) { *d = *p; }",
    "opaque_record_pointer_alias": "int f(struct o *p) { return p != 0; }",
    "stdbool": "_Bool f(_Bool *p) { return *p; }",
}


def _build(root: Path, header: str, library: str, *flags: str) -> None:
    root.mkdir()
    (root / "api.h").write_text(header + "\n")
    (root / "api.c").write_text(f'#include "api.h"\n{library}\n')
    subprocess.run(
        "gcc -std=gnu17 -O2 -g0 -s -shared -fPIC -w api.c -o libapi.so".split()
        + [*flags],
        cwd=root,
        check=True,
    )


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Both libraries of every case, checked against the old client."""
    if not shutil.which("gcc"):
        pytest.skip("missing gcc")
    base = tmp_path_factory.mktemp("clients")
    for name, case in CASES.items():
        root = base / name
        root.mkdir()
        _build(root / "old", case.old, _OLD_LIBRARY.get(name, case.library), *_PLAIN)
        _build(root / "new", case.new, case.library)
        (root / "client.c").write_text(
            f'#include "old/api.h"\nint main(void) {{ {case.client} }}\n'
        )
        subprocess.run(
            "gcc -std=gnu17 -O0 -w client.c -Lold -lapi -o client".split(),
            cwd=root,
            check=True,
        )
        ran = {
            side: subprocess.run(
                [root / "client"],
                env={**os.environ, "LD_LIBRARY_PATH": str(root / side)},
                capture_output=True,
            ).returncode
            for side in ("old", "new")
        }
        assert ran["old"] == 0, (name, ran)
        assert (ran["new"] == 0) is case.works, (name, ran)
    return {name: base / name for name in CASES}


@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize("name", CASES)
def test_a_broken_client_is_never_reported_as_compatible(
    built: dict[str, Path], tmp_path: Path, name: str, backend: str
) -> None:
    from click.testing import CliRunner

    if not shutil.which(backend):
        pytest.skip("missing native frontend")
    config = ["--set", "compile.lang=c", "--set", f"compile.frontend={backend}"]
    runner = CliRunner()

    def run(*args: object) -> int:
        result = runner.invoke(main, [str(a) for a in args])
        assert result.exit_code in (0, 2, 4), result.output
        return result.exit_code

    old, new = built[name] / "old", built[name] / "new"
    for side in (old, new):
        run(
            *("dump", side / "libapi.so", "-H", side / "api.h", *config),
            *("-o", tmp_path / f"{side.name}.json"),
        )
    live = [old / "libapi.so", new / "libapi.so"]
    live += ["-H", f"old={old / 'api.h'}", "-H", f"new={new / 'api.h'}", *config]
    reports = []
    for operands in (live, [tmp_path / "old.json", tmp_path / "new.json"]):
        out = tmp_path / "report.json"
        code = run("compare", *operands, "-o", f"json={out}")
        assert code == (0 if CASES[name].works else 4)
        report = json.loads(out.read_text())
        reports.append((report["verdict"], {c["kind"] for c in report["changes"]}))
    assert reports[0] == reports[1]
