# SPDX-License-Identifier: Apache-2.0
"""One rule for an integer slot, at every width, in every carrier and depth.

``formal/lean/AbiLean/ScalarSlot.lean`` proves that two declarations of one
integer slot agree on every stored value exactly when their signedness is
equal, whatever the width and whatever carries the slot, and that storing -1
finds every disagreement. ``SlotReading.lean`` proves the same behind pointers, in
arrays and through callbacks. Here an old client that is never rebuilt runs
against the new library, and abicheck has to give the answer that client gives.

The library is built by gcc and by clang, and the client has to agree with both.
An optimized clang callee reads a 1- or 2-byte argument from the wider register
that its caller extended, so it sees -1 where a gcc callee sees 255. The ABI
document leaves those upper bits unspecified, so one lucky build proves nothing.
"""

from __future__ import annotations

import dataclasses
import itertools
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="runs ELF clients"),
]


@dataclasses.dataclass(frozen=True)
class _Suite:
    """One header, library and client that use the type in several carriers."""

    header: str
    library: str
    client: str
    #: carrier -> (the symbol and field abicheck names for it, its kind)
    carriers: dict[str, tuple[str, str]]
    #: The kind and severity of a retype that the old client does not notice, and
    #: the exit code when it notices none. A changed derived type is a source break.
    kind_when_alike: str | None
    severity_when_alike: str
    exit_when_alike: int
    cxx: bool = False


_DIRECT_HEADER = """\
struct Rec {{ {t} v; }};
double take({t} v);
double load(struct Rec *r);
{t} give(double *seen);
extern {t} var;
double var_seen(void);
"""
_DIRECT_LIBRARY = """\
#include "api.h"
double take({t} v) {{ return (double)v; }}
double load(struct Rec *r) {{ return (double)r->v; }}
{t} give(double *seen) {{ {t} v = ({t})-1; *seen = (double)v; return v; }}
{t} var = ({t})-1;
double var_seen(void) {{ return (double)var; }}
"""
#: Each line is one carrier: does the client's number equal the library's?
_DIRECT_CLIENT = """\
#include <stdio.h>
#include "api.h"
int main(void) {{
    volatile {t} m = ({t})-1;
    struct Rec r = {{ m }};
    double seen;
    double got = (double)give(&seen);
    printf("param %d\\n", (double)m == take(m));
    printf("field %d\\n", (double)m == load(&r));
    printf("return %d\\n", got == seen);
    printf("variable %d\\n", (double)var == var_seen());
    return 0;
}}
"""
_DERIVED_HEADER = """\
struct Rec {{ {t} arr[3]; {t} *ptr; void (*cb)({t}, double *); }};
double take_ptr(const {t} *p);
double take_arr({t} p[2][2]);
double take_cb({t} (*make)(void));
double load_arr(struct Rec *r);
double load_ptr(struct Rec *r);
double load_cb(struct Rec *r);
{t} *give(double *seen);
extern {t} var[2];
double var_seen(void);
"""
_DERIVED_LIBRARY = """\
#include "api.h"
double take_ptr(const {t} *p) {{ return (double)*p; }}
double take_arr({t} p[2][2]) {{ return (double)p[1][1]; }}
double take_cb({t} (*make)(void)) {{ return (double)make(); }}
double load_arr(struct Rec *r) {{ return (double)r->arr[2]; }}
double load_ptr(struct Rec *r) {{ return (double)*r->ptr; }}
double load_cb(struct Rec *r) {{
    double seen;
    r->cb(({t})-1, &seen);
    return (double)({t})-1 - seen;
}}
{t} *give(double *seen) {{ static {t} v = ({t})-1; *seen = (double)v; return &v; }}
{t} var[2] = {{ 0, ({t})-1 }};
double var_seen(void) {{ return (double)var[1]; }}
"""
_DERIVED_CLIENT = """\
#include <stdio.h>
#include "api.h"
static volatile {t} m = ({t})-1;
static {t} make(void) {{ return m; }}
static void see({t} v, double *out) {{ *out = (double)v; }}
int main(void) {{
    {t} v = m, grid[2][2] = {{ {{ 0, 0 }}, {{ 0, m }} }};
    struct Rec r = {{ {{ 0, 0, m }}, &v, see }};
    double seen, want = (double)v;
    {t} *got = give(&seen);
    printf("pointee %d\\n", want == take_ptr(&v));
    printf("nested_array %d\\n", want == take_arr(grid));
    printf("callback_result %d\\n", want == take_cb(make));
    printf("array_field %d\\n", want == load_arr(&r));
    printf("pointer_field %d\\n", want == load_ptr(&r));
    printf("callback_field %d\\n", load_cb(&r) == 0);
    printf("returned_pointee %d\\n", (double)*got == seen);
    printf("array_variable %d\\n", (double)var[1] == var_seen());
    return 0;
}}
"""
#: References, and names inside a namespace, whose meaning must not matter.
_CXX_HEADER = """\
namespace lib {{
struct Rec {{ {t} &ref; {t} *ptr; }};
double load(Rec &r);
{t} *give(double *seen);
}}
extern "C" double take({t} &v);
extern "C" double take_cb({t} &(*make)());
"""
_CXX_LIBRARY = """\
#include "api.h"
double lib::load(Rec &r) {{ return (double)r.ref + (double)*r.ptr; }}
{t} *lib::give(double *seen) {{ static {t} v = ({t})-1; *seen = (double)v; return &v; }}
double take({t} &v) {{ return (double)v; }}
double take_cb({t} &(*make)()) {{ return (double)make(); }}
"""
_CXX_CLIENT = """\
#include <cstdio>
#include "api.h"
static volatile {t} m = ({t})-1;
static {t} kept = m;
static {t} &make() {{ return kept; }}
int main() {{
    {t} v = m, zero = 0;
    lib::Rec by_ref = {{ v, &zero }}, by_ptr = {{ zero, &v }};
    double seen, want = (double)v;
    {t} *got = lib::give(&seen);
    std::printf("reference %d\\n", want == take(v));
    std::printf("callback_reference %d\\n", want == take_cb(make));
    std::printf("reference_field %d\\n", want == lib::load(by_ref));
    std::printf("scoped_pointer_field %d\\n", want == lib::load(by_ptr));
    std::printf("scoped_returned_pointee %d\\n", (double)*got == seen);
}}
"""
_SUITES = {
    "direct": _Suite(
        _DIRECT_HEADER,
        _DIRECT_LIBRARY,
        _DIRECT_CLIENT,
        {
            "param": ("take", "func_params_changed"),
            "field": ("Rec::v", "type_field_type_changed"),
            "return": ("give", "func_return_changed"),
            "variable": ("var", "var_type_changed"),
        },
        "abi_equivalent_type_changed",
        "risk",
        0,
    ),
    "derived": _Suite(
        _DERIVED_HEADER,
        _DERIVED_LIBRARY,
        _DERIVED_CLIENT,
        {
            "pointee": ("take_ptr", "func_params_changed"),
            "nested_array": ("take_arr", "func_params_changed"),
            "callback_result": ("take_cb", "func_params_changed"),
            "array_field": ("Rec::arr", "type_field_type_changed"),
            "pointer_field": ("Rec::ptr", "type_field_type_changed"),
            "callback_field": ("Rec::cb", "type_field_type_changed"),
            "returned_pointee": ("give", "func_return_changed"),
            "array_variable": ("var", "var_type_changed"),
        },
        None,
        "api_break",
        2,
    ),
    "cxx": _Suite(
        _CXX_HEADER,
        _CXX_LIBRARY,
        _CXX_CLIENT,
        {
            "reference": ("take", "func_params_changed"),
            "callback_reference": ("take_cb", "func_params_changed"),
            "reference_field": ("Rec::ref", "type_field_type_changed"),
            "scoped_pointer_field": ("Rec::ptr", "type_field_type_changed"),
            "scoped_returned_pointee": ("_ZN3lib4giveEPd", "func_return_changed"),
        },
        None,
        "api_break",
        2,
        cxx=True,
    ),
}
_COMPILERS = ("gcc", "clang")
_PAIRS = [
    ("signed char", "unsigned char"),
    ("short", "unsigned short"),
    ("int", "unsigned int"),
    ("long", "unsigned long"),
    ("long long", "unsigned long long"),
    ("__int128", "unsigned __int128"),
    # Another name for the same width and sign: every carrier agrees.
    ("long", "long long"),
    ("unsigned long long", "unsigned long"),
    ("char", "signed char"),
]


def _run(*argv: str, **kwargs: object) -> str:
    proc = subprocess.run(argv, capture_output=True, text=True, **kwargs)  # type: ignore[call-overload]
    assert proc.returncode == 0, f"{' '.join(argv)}\n{proc.stderr}"
    return str(proc.stdout)


@pytest.mark.parametrize("suite", _SUITES.values(), ids=_SUITES)
@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reverse"])
@pytest.mark.parametrize("pair", _PAIRS, ids=lambda p: "-".join(p).replace(" ", "_"))
def test_the_verdict_is_the_old_clients_answer(
    tmp_path: Path, pair: tuple[str, str], reverse: bool, suite: _Suite
) -> None:
    for tool in (*_COMPILERS, "castxml"):
        if shutil.which(tool) is None:
            pytest.skip(f"needs {tool}")
    lang = ["-xc++"] if suite.cxx else []
    types = dict(zip(("old", "new"), reversed(pair) if reverse else pair))
    for side, spelling in types.items():
        root = tmp_path / side
        root.mkdir()
        for name, text in (
            ("api.h", suite.header),
            ("lib.c", suite.library),
            ("client.c", suite.client),
        ):
            (root / name).write_text(text.format(t=spelling), encoding="utf-8")
        for cc in _COMPILERS:
            (root / cc).mkdir()
            shared = ["-shared", "-fPIC", str(root / "lib.c")]
            _run(cc, *lang, "-O2", *shared, "-o", str(root / cc / "libslot.so"))
    old, new = tmp_path / "old", tmp_path / "new"
    agrees = {side: dict.fromkeys(suite.carriers, True) for side in types}
    for cc, built in itertools.product(_COMPILERS, repeat=2):
        client = tmp_path / f"client_{cc}"
        link = [f"-L{old / cc}", "-lslot", "-o", str(client)]
        _run(cc, *lang, "-O2", str(old / "client.c"), *link)
        for side in types:
            path = str(tmp_path / side / built)
            out = _run(str(client), env={**os.environ, "LD_LIBRARY_PATH": path})
            answers = dict(line.split() for line in out.splitlines())
            assert answers.keys() == suite.carriers.keys()
            for carrier, value in answers.items():
                agrees[side][carrier] &= value == "1"
    assert all(agrees["old"].values()), "the control must agree"

    report = tmp_path / "report.json"
    proc = subprocess.run(
        abicheck_command(
            "compare",
            str(old / "gcc" / "libslot.so"),
            str(new / "gcc" / "libslot.so"),
            *("-H", f"old={old / 'api.h'}", "-H", f"new={new / 'api.h'}"),
            *("-o", f"json={report}"),
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    changes = json.loads(report.read_text(encoding="utf-8"))["changes"]
    found: dict[str, set[tuple[str, str]]] = {}
    for change in changes:
        name = "::".join(filter(None, (change["symbol"], change.get("field_name"))))
        found.setdefault(name, set()).add((change["kind"], change["severity"]))
    for carrier, (symbol, kind) in suite.carriers.items():
        expected = (
            (suite.kind_when_alike or kind, suite.severity_when_alike)
            if agrees["new"][carrier]
            else (kind, "breaking")
        )
        assert found.pop(symbol) == {expected}, (carrier, agrees["new"], changes)
    assert not found
    alike = all(agrees["new"].values())
    assert proc.returncode == (suite.exit_when_alike if alike else 4)
