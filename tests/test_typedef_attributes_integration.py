# SPDX-License-Identifier: Apache-2.0
"""An attribute a typedef gains or loses under the same name.

Oracle: a client built against the old header, run with both libraries. It hands
the library an object aligned as its own header asks and no better.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        platform.system() != "Linux" or platform.machine() != "x86_64",
        reason="runs an x86-64 client",
    ),
]

_REC = "struct rec { long a[4]; };\n"
_TYPEDEF = f"{_REC}typedef struct rec rec_t%s;\nvoid use(rec_t *p);\n"
_SOURCE = """#include "api.h"
void use(rec_t *p) { for (int i = 0; i < 4; ++i) p->a[i] = 7; }
"""
_CLIENT = """#include "api.h"
#include <stdint.h>
int main(void) {
  static char room[128];
  uintptr_t at = ((uintptr_t)room + 63) / 64 * 64 + 8;
  use((rec_t *)at);
  return ((rec_t *)at)->a[3] != 7;
}
"""
_ALIGNED = " __attribute__((aligned(%d)))"


def _report(
    tmp_path: Path, headers: tuple[str, str], source: str, backend: str, lang: str
) -> dict[str, dict[str, str]]:
    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    compiler, suffix = ("gcc", "c") if lang == "c" else ("g++", "cpp")
    args = ["compare"]
    for side, header in zip(("old", "new"), headers, strict=True):
        root = tmp_path / side
        root.mkdir()
        (root / "api.h").write_text(header)
        (root / f"api.{suffix}").write_text(source)
        command = [compiler, "-O2", "-w", "-shared", "-fPIC", f"api.{suffix}"]
        subprocess.run([*command, "-o", "libapi.so"], cwd=root, check=True)
        args += [str(root / "libapi.so"), "-H", f"{side}={root / 'api.h'}"]
    out = tmp_path / "report.json"
    args += ["--set", f"compile.lang={lang}", "--set", f"compile.frontend={backend}"]
    result = CliRunner().invoke(main, [*args, "-o", f"json={out}"])
    assert out.exists(), result.output
    report = json.loads(out.read_text())
    return {"": {"verdict": report["verdict"]}} | {
        c["kind"]: c for c in report["changes"]
    }


def _keeps_running(tmp_path: Path) -> bool:
    client = tmp_path / "client.c"
    client.write_text(_CLIENT)
    built = [str(client), "-I", str(tmp_path / "old"), "-L", str(tmp_path / "old")]
    program = tmp_path / "client"
    subprocess.run(["gcc", "-w", *built, "-lapi", "-o", str(program)], check=True)
    results = [
        subprocess.run(
            [str(program)], env={"LD_LIBRARY_PATH": str(tmp_path / side)}
        ).returncode
        for side in ("old", "new")
    ]
    assert results[0] == 0
    return results[1] == 0


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("lang", ["c", "c++"])
@pytest.mark.parametrize(
    ("before", "after"),
    [("", _ALIGNED % 16), ("", _ALIGNED % 8), (_ALIGNED % 8, _ALIGNED % 16), ("", "")],
)
def test_a_stricter_alignment_breaks_a_built_client(
    tmp_path: Path, before: str, after: str, lang: str, backend: str
) -> None:
    source = (
        _SOURCE if lang == "c" else _SOURCE.replace("void use", 'extern "C" void use')
    )
    headers = _TYPEDEF % before, _TYPEDEF % after
    if lang == "c++":
        headers = tuple(h.replace("void use", 'extern "C" void use') for h in headers)
    report = _report(tmp_path, headers, source, backend, lang)
    if lang == "c":
        runs = _keeps_running(tmp_path)
        assert runs is (not after.endswith("(16)))"))
    broken = after.endswith("(16)))")
    assert ("type_alignment_changed" in report) is broken
    assert report[""]["verdict"] == ("BREAKING" if broken else "NO_CHANGE")


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("before", "after", "kind", "verdict"),
    [
        ("typedef int word;", "typedef int word __attribute__((aligned(4)));", "", "NO_CHANGE"),
        ("typedef int word;", "typedef int word __attribute__((aligned(1)));",
         "type_alignment_changed", "COMPATIBLE_WITH_RISK"),
        ("typedef int word __attribute__((may_alias));", "typedef int word;",
         "abi_equivalent_type_changed", "COMPATIBLE_WITH_RISK"),
        ("typedef int word;", "typedef int word __attribute__((may_alias));", "", "NO_CHANGE"),
    ],
)  # fmt: skip
def test_an_attribute_no_exported_slot_needs(
    tmp_path: Path, before: str, after: str, kind: str, verdict: str, backend: str
) -> None:
    headers = tuple(f"{text}\nint z(void);\n" for text in (before, after))
    source = '#include "api.h"\nint z(void) { return 0; }\n'
    report = _report(tmp_path, headers, source, backend, "c")
    assert {k for k in report if k} == ({kind} if kind else set())
    assert report[""]["verdict"] == verdict
