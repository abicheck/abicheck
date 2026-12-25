"""Native GCC projection: the facts a public declaration reaches outside the
public header.

Two width/convention detectors read facts the CastXML backend always carries
and the GCC backend's public-header filter used to drop:

* ``diff_time64`` reads the typedef map. A public ``time_t`` parameter is
  declared in ``<bits/types/time_t.h>``, so the projection kept no ``time_t``
  and a ``_TIME_BITS=64`` rebuild read NO_CHANGE (edit corpus,
  ``time_bits_64`` on ``headers.gcc``).
* ``value_parameter_convention`` reads ``Param.trivial_for_calls_fact``. The
  plugin emitted no call trait, so a by-value class that became
  non-trivial for calls lost ``VALUE_ABI_TRAIT_CHANGED``
  (``by_value_struct_became_nontrivial`` on ``headers.stripped.gcc``).

The rows are the plugin's own schema (``tests/fixtures/native_gcc``), with the
system-header rows a real ``-m32`` ``<time.h>`` parse emits.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from abicheck.extract.headers.gcc.projection import project
from abicheck.model import ParamKind
from tests._native_gcc_fixtures import fixture_header, fixture_rows


def _typedef(name: str, underlying: str, source: str) -> dict[str, Any]:
    return {
        "kind": "type_decl",
        "name": name,
        "qualified": name,
        "type": name,
        "identity": None,
        "source": source,
        "line": 1,
        "system_header": source.startswith("/usr/include"),
        "scope": [],
        "attribute_details": [],
        "deprecated": None,
        "uid": abs(hash(name)) % 100000,
        "type_uid": abs(hash(name)) % 1000,
        "external_linkage": False,
        "inline": False,
        "attributes": None,
        "artificial": False,
        "access": "public",
        "abi": {"encoding": "signed", "size": 4, "alignment": 4, "lanes": 0},
        "underlying_type": underlying,
    }


def _public_function(rows: list[dict[str, Any]], spelling: str) -> dict[str, Any]:
    """The fixture's ``f`` re-spelled to return and take *spelling*."""
    fn = copy.deepcopy(next(r for r in rows if r["kind"] == "function_decl"))
    fn["name"] = fn["qualified"] = fn["mangled"] = "when_next"
    fn["uid"] += 1
    fn["return_type"] = spelling
    fn["type"] = f"{spelling} (struct P *, {spelling})"
    fn["parameters"][1]["type"] = spelling
    return fn


_SYSTEM = "/usr/include/bits/types.h"
_SYSTEM_TIME = "/usr/include/bits/types/time_t.h"


@pytest.mark.parametrize(
    ("spelled", "system", "kept"),
    [
        # The public spelling, followed through the alias chain.
        (
            "time_t",
            [("time_t", "__time_t", _SYSTEM_TIME), ("__time_t", "long int", _SYSTEM)],
            {"time_t": "__time_t", "__time_t": "long int"},
        ),
        # A system typedef no public declaration spells stays out.
        (
            "int",
            [("time_t", "__time_t", _SYSTEM_TIME), ("__time_t", "long int", _SYSTEM)],
            {},
        ),
        # Only the reachable link of two unrelated chains.
        (
            "off_t",
            [
                ("off_t", "__off_t", _SYSTEM),
                ("__off_t", "long int", _SYSTEM),
                ("time_t", "long int", _SYSTEM_TIME),
            ],
            {"off_t": "__off_t", "__off_t": "long int"},
        ),
    ],
)
def test_a_spelled_system_typedef_is_kept_with_its_chain(
    tmp_path: Path,
    spelled: str,
    system: list[tuple[str, str, str]],
    kept: dict[str, str],
) -> None:
    header = fixture_header(tmp_path, "c")
    rows = fixture_rows("c", header)
    end = rows.pop()
    rows += [_typedef(n, u, src) for n, u, src in system]
    rows += [_public_function(rows, spelled), end]

    fields = project(rows, header, language="c")

    system_names = {n for n, _, _ in system}
    got = {k: v for k, v in dict(fields.typedefs).items() if k in system_names}
    assert got == kept


@pytest.mark.parametrize("trivial", [True, False])
@pytest.mark.parametrize(
    ("param_kind", "pointer_depth", "type_spelling"),
    [
        ("value", 0, "n::B"),
        ("reference", 1, "const n::B&"),
        ("pointer", 1, "n::B*"),
    ],
)
def test_a_by_value_record_parameter_carries_the_record_call_trait(
    tmp_path: Path,
    trivial: bool,
    param_kind: str,
    pointer_depth: int,
    type_spelling: str,
) -> None:
    header = fixture_header(tmp_path, "cpp")
    rows = fixture_rows("cpp", header)
    for r in rows:
        if r["kind"] == "record_type" and r["name"] == "n::B":
            r["trivial_for_calls"] = trivial
        if r["kind"] == "function_decl" and r["name"] == "free_fn":
            p = r["parameters"][0]
            p.update(
                type=type_spelling,
                param_kind=param_kind,
                pointer_depth=pointer_depth,
            )

    fields = project(rows, header, language="c++")

    fn = next(f for f in fields.functions if f.name.endswith("free_fn"))
    fact = fn.params[0].trivial_for_calls_fact
    # Itanium: only a record passed by value has a call convention of its own.
    if ParamKind(param_kind) is ParamKind.VALUE:
        assert fact is not None and fact.is_present and fact.value is trivial
    else:
        assert fact is None
    record = next(t for t in fields.types if t.name == "n::B")
    assert record.trivial_for_calls is trivial


@pytest.mark.parametrize(
    ("returned", "by_value"),
    [
        # Itanium 3.1.3: a record or union returned by value has a return
        # convention of its own; nothing else does.
        ({"return_identity": "n::B"}, True),
        ({"return_identity": "n::B", "return_pointer_depth": 1}, False),
        (
            {
                "return_identity": None,
                "return_abi": {
                    "encoding": "signed",
                    "size": 4,
                    "alignment": 4,
                    "lanes": 0,
                },
            },
            False,
        ),
        # A record the parse has no row for is unknown, not "a scalar".
        ({"return_identity": "other::Missing"}, None),
        ({"return_identity": None}, None),
    ],
)
def test_a_return_says_whether_it_is_a_record_by_value(
    tmp_path: Path, returned: dict[str, Any], by_value: bool | None
) -> None:
    header = fixture_header(tmp_path, "cpp")
    rows = fixture_rows("cpp", header)
    for r in rows:
        if r["kind"] == "function_decl" and r["name"] == "free_fn":
            r["return_abi"] = None
            r["return_pointer_depth"] = 0
            r.update(returned)
    fn = next(
        f
        for f in project(rows, header, language="c++").functions
        if f.name.endswith("free_fn")
    )
    fact = fn.return_by_value_fact
    if by_value is None:
        assert fact is None or not fact.is_present
    else:
        assert fact is not None and fact.is_present and fact.value is by_value
