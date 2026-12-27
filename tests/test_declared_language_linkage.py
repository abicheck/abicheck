# SPDX-License-Identifier: Apache-2.0
"""A header that gains or loses ``extern "C"``, whatever the library exports.

The oracle is a C++ client: one built with the old release and run with the
new one, and one built with the new release. No answer is written down.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.language_linkage import declared_linkage_changes
from abicheck.model import Function, Visibility
from abicheck.serialization import load_snapshot, save_snapshot
from tests import _lane_compare as lanes
from tests._abicheck_subprocess import abicheck_command

KIND = "func_language_linkage_changed"
C, CXX = 'extern "C" int f(int);\n', "int f(int);\n"
BLOCK = 'extern "C" {\nint f(int);\nint g(int);\n}\n'
GUARDED = f"#ifdef __cplusplus\n{BLOCK[:12]}\n#endif\nint f(int);\n#ifdef __cplusplus\n}}\n#endif\n"
#: The header is provably C++, so the library's C name does not rename ``f``.
CLASS = "class K;\n"

C_LIB = 'extern "C" int f(int a) { return a; }\nextern "C" int g(int a) { return a; }\n'
CXX_LIB = "int f(int a) { return a; }\nint g(int a) { return a; }\n"
BOTH_LIB = 'int f(int a) { return a; }\nextern "C" int f_c(int a) __asm__("f");\nextern "C" int f_c(int a) { return a; }\n'

#: name: (old header, new header, old library, new library)
EDITS = {
    "lost": (C, CXX, C_LIB, C_LIB),
    "lost_guard": (GUARDED, CXX, C_LIB, C_LIB),
    "lost_block": (BLOCK, "int f(int);\nint g(int);\n", C_LIB, C_LIB),
    "lost_one_of_two": (BLOCK, CXX + 'extern "C" int g(int);\n', C_LIB, C_LIB),
    "lost_in_a_cxx_header": (CLASS + C, CLASS + CXX, C_LIB, C_LIB),
    "lost_with_the_c_name": (C, CXX, C_LIB, CXX_LIB),
    "lost_and_both_exported": (C, CXX, C_LIB, BOTH_LIB),
    "gained": (CXX, C, C_LIB, C_LIB),
    "gained_in_a_cxx_header": (CLASS + CXX, CLASS + C, C_LIB, C_LIB),
    "gained_not_exported": (CXX, C, CXX_LIB, CXX_LIB),
    "gained_with_the_c_name": (CXX, C, CXX_LIB, C_LIB),
    "gained_and_both_exported": (CXX, C, CXX_LIB, BOTH_LIB),
}
#: Nothing about the linkage changed, or nothing shows that it did.
SAME = {
    "c_header_without_a_guard": (CXX, "int f(int);\nint g(int);\n", C_LIB, C_LIB),
    "extern_c": (C, "\n" + C, C_LIB, C_LIB),
    "guard_against_extern_c": (GUARDED, C, C_LIB, C_LIB),
    "cxx": (CXX, "\n" + CXX, CXX_LIB, CXX_LIB),
}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Path, Path]]:
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "castxml", "clang", "strip")
    ):
        pytest.skip("needs ELF, g++, castxml, clang and strip")
    root = tmp_path_factory.mktemp("linkage")
    return {
        name: (
            lanes.build_side(root / name / "old", old_h, old_c, cxx=True),
            lanes.build_side(root / name / "new", new_h, new_c, cxx=True),
        )
        for name, (old_h, new_h, old_c, new_c) in {**EDITS, **SAME}.items()
    }


def _client(side: Path, work: Path) -> Path | None:
    """A C++ client of *side*, or ``None`` when it does not link."""
    work.mkdir()
    (work / "client.cc").write_text(
        '#include "lib.h"\nint main() { return f(3) - 3; }\n', encoding="utf-8"
    )
    linked = subprocess.run(
        ["g++", f"-I{side}", str(work / "client.cc"), str(side / "liblib.so")]
        + ["-o", str(work / "client")],
        capture_output=True,
        text=True,
    )
    assert linked.returncode == 0 or "undefined reference" in linked.stderr
    return work / "client" if linked.returncode == 0 else None


def _client_verdict(old: Path, new: Path, work: Path) -> str:
    before, after = _client(old, work / "before"), _client(new, work / "after")
    if before is not None:
        env = {"LD_LIBRARY_PATH": str(new), "LD_BIND_NOW": "1"}
        if subprocess.run([str(before)], env=env, capture_output=True).returncode:
            return "breaking"
        if after is None:
            return "api_break"
    assert after is not None, "no client of either release links"
    return "compatible"


def _abicheck(*args: object) -> None:
    done = subprocess.run(
        abicheck_command(*map(str, args)), capture_output=True, text=True, timeout=300
    )
    assert done.returncode in (0, 2, 4), done.stdout + done.stderr


def _linkage(
    old: list[object], new: list[object], frontend: str, lang: str | None, out: Path
) -> dict[str, str]:
    """The severity of the linkage finding of each function that has one."""
    options = [f"compile.frontend={frontend}"] + ([f"compile.lang={lang}"] * bool(lang))
    settings = [arg for option in options for arg in ("--set", option)]
    _abicheck(
        "compare", old[0], new[0], *old[1:], *new[1:], *settings, "-o", f"json={out}"
    )
    changes = json.loads(out.read_text(encoding="utf-8"))["changes"]
    return {c["symbol"]: c["severity"] for c in changes if c["kind"] == KIND}


def _live(sides: tuple[Path, Path]) -> list[list[object]]:
    return [
        [side / "stripped.so", "-H", f"{name}={side / 'lib.h'}"]
        for name, side in zip(("old", "new"), sides, strict=True)
    ]


@pytest.mark.parametrize("frontend", lanes.HEADER_LANES)
@pytest.mark.parametrize("name", EDITS)
@pytest.mark.integration
def test_the_finding_says_what_happens_to_a_client(
    built, name: str, frontend: str, tmp_path: Path
) -> None:
    expected = _client_verdict(*built[name], tmp_path)
    found = _linkage(*_live(built[name]), frontend, None, tmp_path / "r.json")
    assert set(found.values()) == {expected}, found
    assert len(found) == (2 if name == "lost_block" else 1)
    declared = _linkage(*_live(built[name]), frontend, "c++", tmp_path / "d.json")
    assert declared == found


@pytest.mark.parametrize("frontend", lanes.HEADER_LANES)
@pytest.mark.parametrize("lang", [None, "c++"])
@pytest.mark.parametrize("name", SAME)
@pytest.mark.integration
def test_a_header_that_kept_its_linkage_has_no_finding(
    built, name: str, lang: str | None, frontend: str, tmp_path: Path
) -> None:
    assert not _linkage(*_live(built[name]), frontend, lang, tmp_path / "r.json")


@pytest.mark.parametrize("name", ["lost_guard", "guard_against_extern_c"])
@pytest.mark.integration
def test_a_c_reading_shows_no_linkage(built, name: str, tmp_path: Path) -> None:
    sides = built[name]
    if name == "guard_against_extern_c":
        sides = (sides[0], sides[0])
    assert not _linkage(*_live(sides), "castxml", "c", tmp_path / "r.json")


@pytest.mark.parametrize("stored", ["old", "new", "both"])
@pytest.mark.parametrize("known", [True, False], ids=["fact", "no-fact"])
@pytest.mark.integration
def test_a_stored_release_keeps_what_its_header_declares(
    built, stored: str, known: bool, tmp_path: Path
) -> None:
    operands = _live(built["lost"])
    for index, side in enumerate(("old", "new")):
        if stored not in (side, "both"):
            continue
        root, path = built["lost"][index], tmp_path / f"{side}.json"
        _abicheck(
            *("dump", root / "stripped.so", "-H", root / "lib.h", "-o", path),
            *("--set", "compile.frontend=castxml", "--set", "compile.lang=c++"),
        )
        if not known:
            snapshot = load_snapshot(path)
            for function in snapshot.declarations.functions:
                function.declared_extern_c = None
            save_snapshot(snapshot, path)
        operands[index] = [path]
    found = _linkage(*operands, "castxml", "c++", tmp_path / "r.json")
    assert found == ({"f": "api_break"} if known else {})


@pytest.mark.parametrize("was", [True, False, None])
@pytest.mark.parametrize("now", [True, False, None])
def test_only_two_known_declarations_can_differ(was: object, now: object) -> None:
    def side(declared: object) -> Function:
        return Function(
            name="f",
            mangled="f",
            return_type="int",
            visibility=Visibility.PUBLIC,
            is_extern_c=True,
            declared_extern_c=declared,
        )

    found = declared_linkage_changes("f", side(was), side(now))
    assert bool(found) == ({was, now} == {True, False})
