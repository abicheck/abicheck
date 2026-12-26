# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""``--used-by`` sees a consumer that reaches a changed type indirectly.

Bug class: a type finding named only the functions that spell the type, and an
executable's import list left out the objects it copies, so a consumer of an
alias, a derived class, a member function or an exported variable was told that
nothing it uses had changed. One library changes; each consumer uses it in one
way. The oracle is which declarations a consumer calls, not the implementation.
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
from abicheck.extract.consumer_imports import read_consumer_imports

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds and links ELF"),
    pytest.mark.skipif(shutil.which("g++") is None, reason="g++ unavailable"),
    pytest.mark.skipif(shutil.which("castxml") is None, reason="castxml unavailable"),
    pytest.mark.skipif(shutil.which("clang++") is None, reason="clang++ unavailable"),
]

_HEADER = """
struct Leaf { %s a; char c; };
struct Derived : Leaf { long t; };
struct Holder { Derived d; };
typedef Leaf leaf_t;
class Impl { public: Impl(); int get() const; private: int m; %s };
int f_base(Derived &);
int f_alias(const leaf_t &);
int f_deep(Holder *);
extern Leaf g_leaf;
extern "C" int other(int);
"""
_SOURCE = """#include "lib.h"
int f_base(Derived &d) { return (int)d.a; }
int f_alias(const leaf_t &l) { return (int)l.a; }
int f_deep(Holder *h) { return (int)h->d.a; }
Leaf g_leaf = {3, 1};
Impl::Impl() : m(4) {}
int Impl::get() const { return m; }
extern "C" int other(int i) { return i; }
"""
#: consumer body -> whether it touches a changed type
CONSUMERS = {
    "base": ("Derived d{}; return f_base(d);", True),
    "alias": ("Leaf l{}; return f_alias(l);", True),
    "field_of_a_field": ("Holder h{}; return f_deep(&h);", True),
    "own_class": ("Impl i; return i.get();", True),
    "variable": ("return (int)g_leaf.a;", True),
    "unrelated": ("return other(1);", False),
}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("used_by")
    (root / "lib.cpp").write_text(_SOURCE)
    for side, header in (
        ("old", _HEADER % ("int", "")),
        ("new", _HEADER % ("float", "long n[4];")),
    ):
        (root / side).mkdir()
        (root / side / "lib.h").write_text(header)
        command = ["g++", "-g", "-Og", "-fPIC", "-shared", "-I", side, "lib.cpp"]
        command += ["-Wl,-soname,liblib.so", "-o", f"{side}/liblib.so"]
        subprocess.run(command, cwd=root, check=True)
        stripped = ["strip", "-g", f"{side}/liblib.so", "-o", f"{side}/stripped.so"]
        subprocess.run(stripped, cwd=root, check=True)
    for name, (body, _) in CONSUMERS.items():
        (root / f"{name}.cpp").write_text(
            '#include "lib.h"\nint main() { ' + body + " }\n"
        )
        command = ["g++", "-O0", "-I", "old", f"{name}.cpp", "old/liblib.so"]
        subprocess.run([*command, "-o", name], cwd=root, check=True)
    return root


@pytest.mark.parametrize("lane", ["castxml", "clang", "dwarf"])
@pytest.mark.parametrize("name", CONSUMERS)
def test_the_scoped_verdict_follows_what_the_consumer_uses(
    built: Path, tmp_path: Path, name: str, lane: str
) -> None:
    library = "liblib.so" if lane == "dwarf" else "stripped.so"
    out = tmp_path / "report.json"
    command = ["compare", *(str(built / s / library) for s in ("old", "new"))]
    command += ["--used-by", str(built / name), "-o", f"json={out}"]
    if lane != "dwarf":
        for side in ("old", "new"):
            command += ["--header", f"{side}={built / side / 'lib.h'}"]
        command += ["--set", f"compile.frontend={lane}", "--set", "compile.lang=c++"]
    result = CliRunner().invoke(main, command)
    assert out.exists(), result.output
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["verdict"] == "BREAKING"
    (consumer,) = report["used_by"]
    affected = CONSUMERS[name][1]
    assert (consumer["verdict"] == "BREAKING") is affected, consumer
    assert (consumer["relevant_change_count"] > 0) is affected


@pytest.mark.parametrize("flags", [["-no-pie", "-fno-pic"], ["-fPIE", "-pie"]])
@pytest.mark.parametrize("access", ["-mno-direct-extern-access", None])
def test_a_copied_object_is_an_import(
    tmp_path: Path, flags: list[str], access: str | None
) -> None:
    """Copied into the executable or read through its GOT, it is one import,
    and an object the executable defines itself is none."""
    (tmp_path / "lib.c").write_text("int shared[4]; int unused;")
    (tmp_path / "app.c").write_text(
        "extern int shared[4]; int own[4];int main(void) { return shared[1] + own[0]; }"
    )
    subprocess.run(
        ["gcc", "-shared", "-fPIC", "lib.c", "-o", "libx.so"], cwd=tmp_path, check=True
    )
    command = ["gcc", *flags, "-rdynamic", "app.c", "./libx.so", "-o", "app"]
    if access is not None:
        command.insert(1, access)
        if subprocess.run(command, cwd=tmp_path, capture_output=True).returncode:
            pytest.skip("this compiler has no indirect extern access")
    subprocess.run(command, cwd=tmp_path, check=True)
    facts = read_consumer_imports(tmp_path / "app", "")
    assert {"shared", "own", "unused"} & facts.requirements.undefined_symbols == {
        "shared"
    }
