# SPDX-License-Identifier: Apache-2.0
"""A by-value class that stops being trivial for calls, on x86-64 and i386.

Itanium C++ ABI 3.1.2: such an argument is passed by address, not copied. An
already built client is the oracle: it runs with both libraries.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

#: slot -> (declaration, definition, client's statement that yields 7)
_SLOTS = {
    "parameter": (
        "int take(int n, R r);",
        "int take(int n, R r) { return n + r.x; }",
        "R r = R(); r.x = 5; int got = take(2, r);",
    ),
    "callback_parameter": (
        "int visit(int (*f)(int, R));",
        "int visit(int (*f)(int, R)) { R r = R(); r.x = 5; return f(2, r); }",
        "int got = visit(add);",
    ),
    "callback_result": (
        "int ask(R (*f)(int));",
        "int ask(R (*f)(int)) { return f(7).x; }",
        "int got = ask(make);",
    ),
    "reference": (
        "int look(int n, const R &r);",
        "int look(int n, const R &r) { return n + r.x; }",
        "R r = R(); r.x = 5; int got = look(2, r);",
    ),
}
_CLIENT = """#include "api.hpp"
{helper}
int main() {{ {use} return got == 7 ? 0 : 1; }}
"""
_HELPERS = {
    "callback_parameter": "static int add(int n, R r) { return n + r.x; }",
    "callback_result": "static R make(int n) { R r = R(); r.x = n; return r; }",
}
#: Members that make the class non-trivial for calls, and one that does not.
_MEMBERS = {
    "copy_constructor": "R() : x(0) {} R(const R &o) : x(o.x) {}",
    "destructor": "~R() {}",
    "copy_assignment": "R &operator=(const R &o) { x = o.x; return *this; }",
}


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF calling conventions"),
]


def _measure(
    tmp_path: Path, monkeypatch, member: str, bits: str, backend: str
) -> tuple[dict[str, bool], dict[str, bool], dict[str, bool]]:
    """Per slot: whether the built client fails, whether the report breaks, and
    whether it names the function whose call changed."""
    if not shutil.which("g++") or not shutil.which(backend):
        pytest.skip(f"needs g++ and {backend}")
    # Headers and a runtime of this width; the fixtures themselves must build.
    probe = tmp_path / "probe.cpp"
    probe.write_text("#include <cstdlib>\nint main() { return std::abs(0); }\n")
    if subprocess.run(["g++", bits, probe, "-o", tmp_path / "probe"]).returncode:
        pytest.skip(f"g++ cannot build with {bits}")
    monkeypatch.setenv("ABICHECK_AST_FRONTEND", backend)
    # An address where a value is due, or the reverse, may be read as a number:
    # a wrong answer and a crash both count.
    broken, reported, named = {}, {}, {}
    for slot, (declaration, definition, use) in _SLOTS.items():
        for side, extra in (("old", ""), ("new", _MEMBERS[member])):
            root = tmp_path / slot / side
            root.mkdir(parents=True)
            (root / "api.hpp").write_text(
                f"struct R {{ int x; {extra} }};\n{declaration}\n"
            )
            (root / "api.cpp").write_text(f'#include "api.hpp"\n{definition}\n')
            build = [
                "g++",
                bits,
                "-shared",
                "-fPIC",
                "-s",
                "-Wl,-soname,libapi.so",
                "-o",
                root / "libapi.so",
            ]
            subprocess.run([*build, root / "api.cpp"], check=True)
        old, new = (tmp_path / slot / side for side in ("old", "new"))
        (old / "client.cpp").write_text(
            _CLIENT.format(helper=_HELPERS.get(slot, ""), use=use)
        )
        client = ["g++", bits, old / "client.cpp", old / "libapi.so"]
        subprocess.run([*client, "-o", old / "client"], check=True)
        codes = [
            subprocess.run(
                [old / "client"], env={"LD_LIBRARY_PATH": str(root)}, check=False
            ).returncode
            for root in (old, new)
        ]
        assert codes[0] == 0
        broken[slot] = codes[1] != 0
        report = tmp_path / slot / "report.json"
        operands = [old / "libapi.so", new / "libapi.so"]
        headers = [f"--header={r.name}={r / 'api.hpp'}" for r in (old, new)]
        CliRunner().invoke(
            main, ["compare", *map(str, operands), *headers, "-o", f"json={report}"]
        )
        found = json.loads(report.read_text())
        reported[slot] = found["verdict"] == "BREAKING"
        function = declaration.split("(")[0].split()[-1]
        named[slot] = any(
            c["kind"] == "value_abi_trait_changed" and function in c["symbol"]
            for c in found["changes"]
        )
    return broken, reported, named


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("bits", ["-m64", "-m32"])
@pytest.mark.parametrize("member", _MEMBERS)
def test_the_report_breaks_exactly_where_a_built_client_does(
    tmp_path: Path, monkeypatch, member: str, bits: str, backend: str
) -> None:
    broken, reported, named = _measure(tmp_path, monkeypatch, member, bits, backend)
    assert broken["parameter"] is (member != "copy_assignment")
    assert named == broken
    if bits == "-m32":  # the canary below
        assert not broken.pop("callback_result")
        del reported["callback_result"]
    assert reported == broken


@pytest.mark.known_gap_canary
def test_an_i386_result_alone_reads_as_a_break(tmp_path: Path, monkeypatch) -> None:
    """Known gap: i386 returns every class through a hidden pointer, so a class
    that only crosses as a result keeps its convention."""
    broken, reported, _ = _measure(
        tmp_path, monkeypatch, "copy_constructor", "-m32", "castxml"
    )
    assert (broken["callback_result"], reported["callback_result"]) == (False, True)
