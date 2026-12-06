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


# Each Itanium <type> production the skipper models, as the one parameter of
# ``ns::Box<int>::f(T)``; the expected tuple is the production spelled by hand.
_PREFIX = "_ZN2ns3BoxIiE1fE"


@pytest.mark.parametrize(
    "param",
    [
        "i",  # builtin
        "PKc",  # pointer to const char
        "RVi",  # reference to volatile int
        "OS_",  # rvalue ref to a substitution
        "u6__bf16",  # vendor extended type
        "Dn",  # nullptr_t
        "DpT_",  # pack expansion
        "DtfpT_E",  # decltype(expr)
        "Dv4_f",  # vector
        "DF16_",  # _Float16
        "DF32x_",  # _Float32x
        "DB8_",  # _BitInt(8)
        "N2ns6WidgetE",  # nested name
        "3FooIiE",  # unscoped template-id
        "St6vectorIiSaIiEE",  # ::std:: name with arguments
        "St4pair",  # ::std:: name without arguments
        "Ss",  # std::string abbreviation
        "S_",  # substitution
        "PFviE",  # pointer to function
        "PFYviE",  # extern "C" function
        "PFvRiE",  # function taking int&
        "A3_i",  # array
        "M3Fooi",  # pointer to data member
        "M3FooFviE",  # pointer to member function
    ],
)
def test_each_type_production_is_one_parameter(param: str) -> None:
    sig = instantiation_signature(_PREFIX + param)
    assert sig == ("N2ns3BoxIiE1fE", None, (param,))


@pytest.mark.parametrize(
    "symbol",
    [
        _PREFIX + "Dv4f",  # vector without '_'
        _PREFIX + "DF16",  # _FloatN without '_'
        _PREFIX + "A3i",  # array without '_'
        _PREFIX + "PFvi",  # function type never closed
        _PREFIX + "Q",  # not a modelled production
        _PREFIX + "K",  # qualifier with no type
        _PREFIX + "D",  # truncated D-form
        _PREFIX + "M3Foo",  # member pointer without its member type
        _PREFIX + "u99x",  # vendor name past the end
        "_ZN2ns3BoxIiE1f",  # nested name never closed
        "_ZN2ns3BoxIiE1fEv"[:-1],  # no parameter types
        "_ZN2ns3BoxIiE!fEv",  # unknown component
        "_Z3fooIiE",  # template with only a return type
    ],
)
def test_malformed_encodings_are_not_claimed(symbol: str) -> None:
    assert instantiation_signature(symbol) is None


@pytest.mark.parametrize(
    ("symbol", "key"),
    [
        ("_ZNK2ns3BoxIiE3getEv", "NK2ns3BoxIiE3getE"),  # cv-qualified member
        ("_ZN2ns3BoxIiEplERKS1_", "N2ns3BoxIiEplE"),  # operator+
        ("_ZN2ns3BoxIiEC1IlEET_", "N2ns3BoxIiEC1IlEE"),  # template constructor
        ("_ZNSt6vectorIiSaIiEE4sizeEv", "NSt6vectorIiSaIiEE4sizeE"),  # St in N
        ("_ZSt4swapIiEvRT_S1_", "St4swapIiE"),  # ::std function template
    ],
)
def test_name_encoding_shapes(symbol: str, key: str) -> None:
    sig = instantiation_signature(symbol)
    assert sig is not None and sig[0] == key


def test_ambiguous_removals_never_pair() -> None:
    a, b = _MEMBER + "i", _MEMBER + "il"
    new = _MEMBER + "l"
    changes = [
        _change(ChangeKind.FUNC_REMOVED, a),
        _change(ChangeKind.FUNC_REMOVED, b),
        _change(ChangeKind.FUNC_ADDED, new),
    ]
    got = pair_instantiation_replacements(changes, [a, b], [new])
    assert [c.kind for c in got] == [c.kind for c in changes]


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


def test_an_unparseable_overload_still_blocks_the_pair() -> None:
    # get(A[abi:tag]) shares get's key though its parameter does not parse
    old, new = _MEMBER + "i", _MEMBER + "l"
    tagged = _MEMBER + "1AB3tag"
    assert instantiation_signature(tagged) is None
    changes = [
        _change(ChangeKind.FUNC_REMOVED, old),
        _change(ChangeKind.FUNC_ADDED, new),
    ]
    got = pair_instantiation_replacements(changes, [old, tagged], [new, tagged])
    assert [c.kind for c in got] == [ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_ADDED]


@pytest.mark.parametrize(
    ("old_ret", "new_ret", "params", "expected"),
    [
        # builtin returns are not substitution candidates: S1_ means the same
        ("i", "l", "S1_", ChangeKind.FUNC_RETURN_CHANGED),
        # a class return enters the table, so S1_ may name different types
        ("N3api1AE", "N3api1BE", "S1_", None),
        # no back-reference: equal text is equal types
        ("N3api1AE", "N3api1BE", "i", ChangeKind.FUNC_RETURN_CHANGED),
    ],
)
def test_return_change_needs_unambiguous_parameters(
    old_ret: str, new_ret: str, params: str, expected: ChangeKind | None
) -> None:
    old = _FUNC_TEMPLATE + old_ret + params
    new = _FUNC_TEMPLATE + new_ret + params
    changes = [
        _change(ChangeKind.FUNC_REMOVED, old),
        _change(ChangeKind.FUNC_ADDED, new),
    ]
    got = pair_instantiation_replacements(changes, [old], [new])
    if expected is None:
        assert [c.kind for c in got] == [ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_ADDED]
    else:
        assert [c.kind for c in got] == [expected]


def test_pairing_keeps_the_removed_binding_and_skips_kept_exports() -> None:
    old, new = _MEMBER + "i", _MEMBER + "l"
    removal = _change(ChangeKind.FUNC_REMOVED, old)
    removal.symbol_binding = "weak"
    (paired,) = pair_instantiation_replacements(
        [removal, _change(ChangeKind.FUNC_ADDED, new)], [old], [new]
    )
    assert paired.symbol_binding == "weak"
    # a removal whose export survives was graded, not replaced
    kept = _change(ChangeKind.FUNC_REMOVED, old)
    kept.modulation_reason = "declaration_removed_export_kept"
    got = pair_instantiation_replacements(
        [kept, _change(ChangeKind.FUNC_ADDED, new)], [old], [new]
    )
    assert [c.kind for c in got] == [ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_ADDED]


def test_a_noexcept_function_pointer_return_is_not_split_into_parameters() -> None:
    # Do is a prefix of a function type, never a complete type of its own
    assert instantiation_signature("_Z4pickIiEPDoFvvET_") is None
    # a complete two-letter builtin still parses
    assert instantiation_signature("_Z4pickIiEDnT_") == ("4pickIiE", "Dn", ("T_",))


class TestPairingInvariants:
    """The pairing primitive's contract over every ordering and pairing of
    the edit domain above, with an oracle written from ``_EDITS``."""

    # edits whose name keys are pairwise distinct, so in one change list
    # each key has one candidate per side (the rest of _EDITS reuses keys)
    _DISTINCT = (
        "member_param_retyped",
        "template_return_retyped",
        "not_an_instantiation",
    )

    @classmethod
    def _edits(cls) -> list[tuple[str, str, object]]:
        return [_EDITS[e] for e in cls._DISTINCT]

    @classmethod
    def _domain(cls) -> list:
        changes = []
        for old, new, _ in cls._edits():
            changes.append(_change(ChangeKind.FUNC_REMOVED, old))
            changes.append(_change(ChangeKind.FUNC_ADDED, new))
        return changes

    @staticmethod
    def _summary(changes: list) -> list[tuple[str, str]]:
        return sorted((c.kind.value, c.symbol) for c in changes)

    def test_order_independent(self) -> None:
        import itertools
        import random

        base = self._domain()
        olds = [o for o, _, _ in self._edits()]
        news = [n for _, n, _ in self._edits()]
        want = self._summary(pair_instantiation_replacements(base, olds, news))
        rng = random.Random(0)
        for _ in range(50):
            shuffled = rng.sample(base, len(base))
            got = pair_instantiation_replacements(shuffled, olds, news)
            assert self._summary(got) == want
        for perm in itertools.permutations(base[:4]):
            got = pair_instantiation_replacements(list(perm), olds, news)
            assert self._summary(got) == self._summary(
                pair_instantiation_replacements(base[:4], olds, news)
            )

    def test_conservation(self) -> None:
        """Every input change is either passed through untouched, or is one
        half of exactly one pair the oracle expects."""
        base = self._domain()
        olds = [o for o, _, _ in self._edits()]
        news = [n for _, n, _ in self._edits()]
        got = pair_instantiation_replacements(base, olds, news)
        expected_pairs = {o: k for o, _, k in self._edits() if k is not None}
        paired_new = {n for _, n, k in self._edits() if k is not None}
        kept = [
            c
            for c in base
            if c.symbol not in expected_pairs and c.symbol not in paired_new
        ]
        assert all(any(g is c for g in got) for c in kept)
        signature = {
            c.symbol: c.kind
            for c in got
            if c.kind
            in (ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.FUNC_RETURN_CHANGED)
        }
        assert signature == expected_pairs
        assert len(got) == len(base) - len(expected_pairs)

    @pytest.mark.parametrize("old, new, kind", list(_EDITS.values()))
    def test_any_second_candidate_blocks_the_pair(
        self, old: str, new: str, kind
    ) -> None:
        # a second same-key symbol on either side makes the key ambiguous
        for olds, news in (([old, old + "i"], [new]), ([old], [new, new + "i"])):
            got = pair_instantiation_replacements(
                [
                    _change(ChangeKind.FUNC_REMOVED, old),
                    _change(ChangeKind.FUNC_ADDED, new),
                ],
                olds,
                news,
            )
            assert [c.kind for c in got] == [
                ChangeKind.FUNC_REMOVED,
                ChangeKind.FUNC_ADDED,
            ]

    @pytest.mark.parametrize("old, new, kind", list(_EDITS.values()))
    def test_suppression_matches_pair_confirmation(
        self, old: str, new: str, kind
    ) -> None:
        """``uniquely_replaced_keys`` names a key exactly when pairing turns
        its removal into a signature finding."""
        from types import SimpleNamespace

        from abicheck.compare.instantiation_replacement import uniquely_replaced_keys

        def snap(sym: str):
            return SimpleNamespace(
                declarations=SimpleNamespace(functions=[SimpleNamespace(mangled=sym)])
            )

        keys = uniquely_replaced_keys(snap(old), snap(new))  # type: ignore[arg-type]
        got = pair_instantiation_replacements(
            [
                _change(ChangeKind.FUNC_REMOVED, old),
                _change(ChangeKind.FUNC_ADDED, new),
            ],
            [old],
            [new],
        )
        assert bool(keys) is (kind is not None)
        assert (len(got) == 1) is (kind is not None)
