# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Two gaps that kept public template instantiations out of the contract.

1. The header parsers built their public set from ``-H``/public dirs only,
   while ``apply_provenance`` also counts every ``-I`` root that owns a
   declared public header. With one umbrella header (oneDAL:
   ``-H oneapi/dal.hpp -I include``) every declaration classified public but
   every class-template table came out empty, so no instantiation of a
   template declared in an included header was admitted.
2. Exported constructors/destructors are class artifacts, exempt from
   ``undeclared_export_symbols``; a public instantiation's structors were
   never examined, and removing ``Box<W>::Box()`` read ``UNKNOWN_UNRESOLVED``
   (COMPATIBLE) under ``--contract public`` while the plain compare read
   BREAKING.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.extract.public_include_roots import public_include_roots
from tests._abicheck_subprocess import abicheck_command, abicheck_env

# -- Unit: which -I roots are public ---------------------------------------


@pytest.mark.parametrize(
    ("headers", "dirs", "includes", "expected"),
    [
        # a root holding the umbrella header is public; a sibling root is not
        (["inc/api/umbrella.hpp"], [], ["inc", "dep"], ["inc"]),
        # a root holding a declared public directory is public too
        ([], ["inc/api"], ["dep", "inc"], ["inc"]),
        # a root already declared public is not repeated
        ([], ["inc"], ["inc"], []),
        # nothing declared public: no root becomes public by itself
        ([], [], ["inc", "dep"], []),
        # no -I roots at all
        (["inc/api/umbrella.hpp"], [], [], []),
    ],
)
def test_owning_include_roots_are_public(
    tmp_path: Path,
    headers: list[str],
    dirs: list[str],
    includes: list[str],
    expected: list[str],
) -> None:
    for rel in ("inc/api", "dep"):
        (tmp_path / rel).mkdir(parents=True, exist_ok=True)
    (tmp_path / "inc/api/umbrella.hpp").write_text("", encoding="utf-8")
    got = public_include_roots(
        [str(tmp_path / h) for h in headers],
        [str(tmp_path / d) for d in dirs],
        [str(tmp_path / i) for i in includes],
    )
    assert [Path(g).relative_to(tmp_path).as_posix() for g in got] == expected


# -- Integration -------------------------------------------------------------

_UMBRELLA = '#pragma once\n#include "api/box.hpp"\n'
_BOX = (
    "#pragma once\n"
    "struct W {{ int a; }};\n"
    "namespace detail {{ struct H {{ int a; }}; }}\n"
    "template <class T> struct Box {{ Box(); ~Box(); int f(); T t; }};\n"
)
_SOURCE = (
    '#include "api/box.hpp"\n'
    "template <class T> Box<T>::Box() {{}}\n"
    "template <class T> Box<T>::~Box() {{}}\n"
    "template <class T> int Box<T>::f() {{ return 1; }}\n"
    "{instantiation}\n"
)


def _require(*tools: str) -> None:
    for tool in tools:
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} not installed")


def _run(*args: object) -> None:
    run = subprocess.run(
        abicheck_command(*args),
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    assert run.returncode in (0, 1, 2, 4), run.stderr


def _side(tmp: Path, tag: str, instantiation: str) -> tuple[Path, Path, Path]:
    d = tmp / tag
    (d / "include" / "api").mkdir(parents=True)
    (d / "include" / "umbrella.hpp").write_text(_UMBRELLA, encoding="utf-8")
    (d / "include" / "api" / "box.hpp").write_text(_BOX.format(), encoding="utf-8")
    src = d / "api.cpp"
    src.write_text(_SOURCE.format(instantiation=instantiation), encoding="utf-8")
    lib = d / "lib.so"
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-I", str(d / "include"), str(src), "-o", str(lib)],
        check=True,
    )
    return lib, d / "include" / "umbrella.hpp", d / "include"


def _cfg(tmp: Path, frontend: str) -> Path:
    cfg = tmp / "cfg.yml"
    cfg.write_text(f"compile:\n  frontend: {frontend}\n  lang: c++\n", "utf-8")
    return cfg


def _structor_relevance(tmp: Path, frontend: str, argument: str) -> tuple[str, set]:
    """Drop the explicit class instantiation of ``Box<argument>`` (keeping
    ``f``) and compare stored snapshots under the public contract."""
    old = _side(tmp, "v1", f"template struct Box<{argument}>;")
    new = _side(tmp, "v2", f"template int Box<{argument}>::f();")
    cfg = _cfg(tmp, frontend)
    snaps = []
    for lib, umbrella, inc in (old, new):
        snap = lib.with_suffix(".json")
        _run("dump", lib, "-H", umbrella, "-I", inc, "--config", cfg, "-o", snap)
        snaps.append(snap)
    out = tmp / "r.json"
    _run("compare", *snaps, "--contract", "public", "-o", f"json={out}")
    report = json.loads(out.read_text(encoding="utf-8"))
    relevance = {
        c["contract_relevance"]
        for c in report["changes"]
        if c["kind"] == "func_removed_elf_only"
    }
    return report["verdict"], relevance


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_umbrella_root_fills_the_class_template_tables(
    tmp_path: Path, frontend: str
) -> None:
    _require("g++", frontend)
    lib, umbrella, inc = _side(tmp_path, "v1", "template struct Box<W>;")
    snap = tmp_path / "s.json"
    _run(
        "dump",
        lib,
        "-H",
        umbrella,
        "-I",
        inc,
        "--config",
        _cfg(tmp_path, frontend),
        "-o",
        snap,
    )
    from abicheck.serialization import load_snapshot

    loaded = load_snapshot(snap)
    assert loaded.class_template_min_args == {"Box": 1}
    assert loaded.class_template_defined == {"Box": True}


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_removed_structors_of_a_public_instantiation_break_the_contract(
    tmp_path: Path, frontend: str
) -> None:
    _require("g++", frontend)
    assert _structor_relevance(tmp_path, frontend, "W") == (
        "BREAKING",
        {"IN_CONTRACT"},
    )


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_structors_over_an_internal_argument_stay_unadmitted(
    tmp_path: Path, frontend: str
) -> None:
    _require("g++", frontend)
    verdict, relevance = _structor_relevance(tmp_path, frontend, "detail::H")
    assert "IN_CONTRACT" not in relevance
    assert relevance  # the removals are still recorded, never dropped
