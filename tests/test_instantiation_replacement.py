"""A template instantiation removed and re-added under another function type
is one signature change, not a removal and an unrelated addition.

Unit half: the pairing rule over a small exhaustive domain of edits
(parameter retyped, parameter added, return retyped, both retyped, cv change,
template argument changed, overload present), each expected kind written by
hand from the Itanium rules. Integration half: real g++ libraries through the
public CLI, binary-only and with headers on both backends, live and stored.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.compare.instantiation_replacement import (
    instantiation_signature,
    pair_instantiation_replacements,
)
from abicheck.diff_helpers import make_change
from abicheck.model.change_catalog.kinds import ChangeKind
from tests._abicheck_subprocess import abicheck_command, abicheck_env

# -- Unit ------------------------------------------------------------------

_MEMBER = "_ZN3api3BoxIiE3getE"  # api::Box<int>::get
_FUNC_TEMPLATE = "_ZN3api5twiceIiEE"  # api::twice<int>, return type mangled

# (old symbol, new symbol, expected kind or None when the pair must not form)
_EDITS = {
    "member_param_retyped": (
        _MEMBER + "i",
        _MEMBER + "l",
        ChangeKind.FUNC_PARAMS_CHANGED,
    ),
    "member_param_added": (
        _MEMBER + "i",
        _MEMBER + "il",
        ChangeKind.FUNC_PARAMS_CHANGED,
    ),
    "template_param_retyped": (
        _FUNC_TEMPLATE + "T_S1_i",
        _FUNC_TEMPLATE + "T_S1_l",
        ChangeKind.FUNC_PARAMS_CHANGED,
    ),
    "template_return_retyped": (
        _FUNC_TEMPLATE + "iS1_",
        _FUNC_TEMPLATE + "lS1_",
        ChangeKind.FUNC_RETURN_CHANGED,
    ),
    # Both moved: the return renumbers substitutions, so nothing is claimed.
    "template_return_and_param_retyped": (
        _FUNC_TEMPLATE + "ii",
        _FUNC_TEMPLATE + "ll",
        None,
    ),
    # A different instantiation, a cv change and a plain function never pair.
    "template_argument_changed": ("_ZN3api3BoxIiE3getEi", "_ZN3api3BoxIlE3getEi", None),
    "member_became_const": ("_ZN3api3BoxIiE3getEv", "_ZNK3api3BoxIiE3getEv", None),
    "not_an_instantiation": ("_ZN3api6Widget3getEi", "_ZN3api6Widget3getEl", None),
}


def _change(kind: ChangeKind, symbol: str):
    return make_change(kind, symbol=symbol, description=symbol)


@pytest.mark.parametrize("edit", sorted(_EDITS))
@pytest.mark.parametrize(
    ("removal", "addition"),
    [
        (ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_ADDED),
        (ChangeKind.FUNC_REMOVED_ELF_ONLY, ChangeKind.FUNC_ADDED_ELF_ONLY),
    ],
)
def test_pairing_rule(edit: str, removal: ChangeKind, addition: ChangeKind) -> None:
    old, new, expected = _EDITS[edit]
    changes = [_change(removal, old), _change(addition, new)]
    got = pair_instantiation_replacements(changes, [old], [new])
    if expected is None:
        assert [c.kind for c in got] == [removal, addition]
    else:
        (finding,) = got
        assert finding.kind is expected
        assert (finding.symbol, finding.old_value, finding.new_value) == (old, old, new)


def test_an_overload_on_either_side_blocks_the_pair() -> None:
    old, new = _MEMBER + "i", _MEMBER + "l"
    overload = _MEMBER + "d"  # get(double), same instantiation key
    changes = [
        _change(ChangeKind.FUNC_REMOVED, old),
        _change(ChangeKind.FUNC_ADDED, new),
    ]
    for old_set, new_set in (([old, overload], [new]), ([old], [new, overload])):
        got = pair_instantiation_replacements(changes, old_set, new_set)
        assert [c.kind for c in got] == [ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_ADDED]


@pytest.mark.parametrize(
    ("symbol", "expected"),
    [
        ("_ZN3api3BoxIiEC2Ev", ("N3api3BoxIiEC2E", None, ("v",))),
        ("_ZN3api3BoxIiED1Ev", ("N3api3BoxIiED1E", None, ("v",))),
        ("_ZN3api3BoxIiE4findIlEEbT_", ("N3api3BoxIiE4findIlEE", "b", ("T_",))),
        ("_ZN3api3BoxIiEcviEv", ("N3api3BoxIiEcviE", None, ("v",))),
        ("_Z1fIiEvPFviEA3_iM1Ai", ("1fIiE", "v", ("PFviE", "A3_i", "M1Ai"))),
        ("_ZN3api3BoxIiE3getEv.cold", ("N3api3BoxIiE3getE", None, ("v",))),
        ("_ZN3api6Widget3getEv", None),
        ("plain_c_symbol", None),
    ],
)
def test_signature_parse(symbol: str, expected: object) -> None:
    assert instantiation_signature(symbol) == expected


# -- Integration -----------------------------------------------------------

_HEADER = """#pragma once
namespace api {{
struct Widget {{ int id; }};
template <class T> struct Box {{ T get(const T& d, {p} n); }};
template <class T> T twice(T x, {p} k);
}}
"""
_SOURCE = """#include "api.hpp"
namespace api {{
template <class T> T Box<T>::get(const T& d, {p} n) {{ return d; }}
template struct Box<Widget>;
template <class T> T twice(T x, {p} k) {{ return x; }}
template int twice<int>(int, {p});
}}
"""
_PAIRED = {"_ZN3api3BoxINS_6WidgetEE3getERKS1_i", "_ZN3api5twiceIiEET_S1_i"}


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


def _build(tmp: Path) -> list[tuple[Path, Path]]:
    sides = []
    for tag, p in (("v1", "int"), ("v2", "long")):
        d = tmp / tag
        d.mkdir()
        (d / "api.hpp").write_text(_HEADER.format(p=p), encoding="utf-8")
        (d / "api.cpp").write_text(_SOURCE.format(p=p), encoding="utf-8")
        lib = d / "lib.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-g",
                "-shared",
                "-fPIC",
                str(d / "api.cpp"),
                "-o",
                str(lib),
            ],
            check=True,
        )
        sides.append((lib, d / "api.hpp"))
    return sides


def _findings(report_path: Path) -> dict[str, set[str]]:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for c in report["changes"]:
        out.setdefault(c["symbol"], set()).add(c["kind"])
    return out


def _assert_paired(findings: dict[str, set[str]]) -> None:
    for symbol in _PAIRED:
        assert "func_params_changed" in findings.get(symbol, set()), findings
    gone = {
        "func_removed",
        "func_removed_elf_only",
        "instantiation_missing_from_binary",
    }
    added = {"func_added", "func_added_elf_only"}
    for symbol, kinds in findings.items():
        assert not (kinds & gone and symbol in _PAIRED), (symbol, kinds)
        assert not (kinds & added and symbol.replace("_l", "_i") in _PAIRED), (
            symbol,
            kinds,
        )


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
def test_binary_only_pairs(tmp_path: Path) -> None:
    _require("g++")
    (old, _), (new, _) = _build(tmp_path)
    out = tmp_path / "r.json"
    _run("compare", old, new, "-o", f"json={out}")
    _assert_paired(_findings(out))


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_header_aware_pairs_live_and_stored(tmp_path: Path, frontend: str) -> None:
    _require("g++", frontend)
    (old, old_h), (new, new_h) = _build(tmp_path)
    cfg = tmp_path / "cfg.yml"
    cfg.write_text(f"compile:\n  frontend: {frontend}\n  lang: c++\n", "utf-8")
    live = tmp_path / "live.json"
    _run(
        "compare",
        old,
        new,
        "--header",
        f"old={old_h}",
        "--header",
        f"new={new_h}",
        "--config",
        cfg,
        "--contract",
        "public",
        "-o",
        f"json={live}",
    )
    snaps = []
    for lib, hdr in ((old, old_h), (new, new_h)):
        snap = lib.with_suffix(".json")
        _run("dump", lib, "-H", hdr, "--config", cfg, "-o", snap)
        snaps.append(snap)
    stored = tmp_path / "stored.json"
    _run("compare", *snaps, "--contract", "public", "-o", f"json={stored}")
    for path in (live, stored):
        _assert_paired(_findings(path))
