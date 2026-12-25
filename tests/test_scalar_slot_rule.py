# SPDX-License-Identifier: Apache-2.0
"""One rule for an integer slot, at every width and in every carrier.

``formal/lean/AbiLean/ScalarSlot.lean`` proves that two declarations of one
integer slot agree on every stored value exactly when their signedness is
equal, whatever the width and whatever carries the slot, and that storing -1
finds every disagreement. Here an old client that is never rebuilt runs
against the new library, and abicheck has to give the answer that client gives.

The library is built by gcc and by clang, and the client has to agree with both.
An optimized clang callee reads a 1- or 2-byte argument from the wider register
that its caller extended, so it sees -1 where a gcc callee sees 255. The ABI
document leaves those upper bits unspecified, so one lucky build proves nothing.
"""

from __future__ import annotations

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

_HEADER = """\
struct Rec {{ {t} v; }};
double take({t} v);
double load(struct Rec *r);
{t} give(double *seen);
extern {t} var;
double var_seen(void);
"""
_LIBRARY = """\
#include "api.h"
double take({t} v) {{ return (double)v; }}
double load(struct Rec *r) {{ return (double)r->v; }}
{t} give(double *seen) {{ {t} v = ({t})-1; *seen = (double)v; return v; }}
{t} var = ({t})-1;
double var_seen(void) {{ return (double)var; }}
"""
#: Each line is one carrier: does the client's number equal the library's?
_CLIENT = """\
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
#: carrier -> the symbol abicheck's finding names for it.
_SYMBOL = {"param": "take", "field": "Rec", "return": "give", "variable": "var"}
_KINDS = {
    "param": "func_params_changed",
    "field": "type_field_type_changed",
    "return": "func_return_changed",
    "variable": "var_type_changed",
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
]


def _run(*argv: str, **kwargs: object) -> str:
    proc = subprocess.run(argv, capture_output=True, text=True, **kwargs)  # type: ignore[call-overload]
    assert proc.returncode == 0, f"{' '.join(argv)}\n{proc.stderr}"
    return str(proc.stdout)


@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reverse"])
@pytest.mark.parametrize("pair", _PAIRS, ids=lambda p: "-".join(p).replace(" ", "_"))
def test_the_verdict_is_the_old_clients_answer(
    tmp_path: Path, pair: tuple[str, str], reverse: bool
) -> None:
    for tool in (*_COMPILERS, "castxml"):
        if shutil.which(tool) is None:
            pytest.skip(f"needs {tool}")
    types = dict(zip(("old", "new"), reversed(pair) if reverse else pair))
    for side, spelling in types.items():
        root = tmp_path / side
        root.mkdir()
        for name, text in (
            ("api.h", _HEADER),
            ("lib.c", _LIBRARY),
            ("client.c", _CLIENT),
        ):
            (root / name).write_text(text.format(t=spelling), encoding="utf-8")
        for cc in _COMPILERS:
            (root / cc).mkdir()
            shared = ["-shared", "-fPIC", str(root / "lib.c")]
            _run(cc, "-O2", *shared, "-o", str(root / cc / "libslot.so"))
    old, new = tmp_path / "old", tmp_path / "new"
    agrees = {side: dict.fromkeys(_SYMBOL, True) for side in types}
    for cc, built in itertools.product(_COMPILERS, repeat=2):
        client = tmp_path / f"client_{cc}"
        link = [f"-L{old / cc}", "-lslot", "-o", str(client)]
        _run(cc, "-O2", str(old / "client.c"), *link)
        for side in types:
            path = str(tmp_path / side / built)
            out = _run(str(client), env={**os.environ, "LD_LIBRARY_PATH": path})
            answers = dict(line.split() for line in out.splitlines())
            assert answers.keys() == _SYMBOL.keys()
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
    for carrier, symbol in _SYMBOL.items():
        kinds = {c["kind"] for c in changes if c["symbol"].split("::")[0] == symbol}
        expected = (
            "abi_equivalent_type_changed" if agrees["new"][carrier] else _KINDS[carrier]
        )
        assert kinds == {expected}, (carrier, agrees["new"], changes)
    assert proc.returncode == (0 if all(agrees["new"].values()) else 4)
