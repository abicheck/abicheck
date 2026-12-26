# SPDX-License-Identifier: Apache-2.0
"""Which lost exports were only the library's copy of an inline function.

The linked programs behind these answers are in
``tests/test_class_member_client_oracle_integration.py``.
"""

from __future__ import annotations

import pytest

from abicheck.extract.headers.clang.source_names import source_name_entries
from abicheck.model import AbiSnapshot, Function
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.source_name_table import CLIENT_BODY, MODULE_EXPORT
from abicheck.policy.client_compiled_bodies import (
    SYMBOL_LOST_KINDS,
    ClientCompiledBodies,
)

_M = "_ZN1L1mEi"
_CTOR = "_ZN1LC%dEi"
_DTOR = "_ZN1LD%dEv"


def _lost(
    symbol=_M,
    *,
    kind=ChangeKind.FUNC_REMOVED,
    rows=(_M,),
    more=(),
    exports=(),
    functions=(),
    **sides,
):
    old = AbiSnapshot(
        library="l",
        version="1",
        functions=list(functions),
        cxx_source_names={**{CLIENT_BODY + r: "" for r in rows}, **dict(more)},
        **sides,
    )
    change = Change(kind=kind, symbol=symbol, description="d")
    return ClientCompiledBodies(old, set(exports)).lost_only_a_copy(change)


def _function(mangled, **fields):
    return Function(name="m", mangled=mangled, return_type="int", **fields)


@pytest.mark.parametrize("kind", sorted(SYMBOL_LOST_KINDS))
def test_a_recorded_body_is_the_clients_own(kind):
    known = [_function(_M, is_inline=True)]
    assert _lost(kind=kind, functions=known)
    # No row: ``is_inline`` alone does not say the client has a body.
    assert not _lost(kind=kind, functions=known, rows=())


def test_a_symbol_that_stays_can_replace_the_clients_copy():
    known = [_function(_M, is_inline=True)]
    assert not _lost(functions=known, exports=[_M])
    assert not _lost(kind=ChangeKind.FUNC_RETURN_CHANGED, functions=known)


def test_a_virtual_and_an_unknown_function_keep_the_break():
    assert not _lost(functions=[_function(_M, is_inline=True, is_virtual=True)])
    assert not _lost(functions=[])


def test_a_module_or_a_pe_client_can_import_the_body():
    known = [_function(_M, is_inline=True)]
    assert not _lost(functions=known, more=[(MODULE_EXPORT + "L", "+m")])
    from abicheck.model.pe_facts import PeMetadata

    assert not _lost(functions=known, pe=PeMetadata())


def test_every_variant_of_a_constructor_is_compiled_with_the_named_one():
    named = [_CTOR % 1]
    assert _lost(_CTOR % 2, rows=named, kind=ChangeKind.FUNC_REMOVED_ELF_ONLY)
    assert not _lost("_ZN1LC2El", rows=named)
    # A destructor can be virtual, so its declaration has to be known.
    named = [_DTOR % 1]
    assert not _lost(_DTOR % 2, rows=named)
    assert _lost(_DTOR % 2, rows=named, functions=[_function(_DTOR % 1)])
    virtual = _function(_DTOR % 1, is_virtual=True)
    assert not _lost(_DTOR % 0, rows=named, functions=[virtual])


@pytest.mark.parametrize(
    ("symbols", "rows", "exports", "lost"),
    [
        (["_ZN1T1mEv", "_ZN1TeqEi"], ["_ZN1T1mEv", "_ZN1TeqEi"], [], True),
        # One of them was the library's own: a built program needs it.
        (["_ZN1T1mEv", "_ZN1TeqEi"], ["_ZN1T1mEv"], [], False),
        (["_ZN1T1mEv", "_ZN1TeqEi"], ["_ZN1T1mEv", "_ZN1TeqEi"], ["_ZN1T1mEv"], False),
        # A member the headers do not record proves nothing.
        (["_ZN1T1mEv"], ["_ZN1T1mEv"], [], False),
    ],
)
def test_a_rename_batch_is_no_worse_than_the_losses_in_it(symbols, rows, exports, lost):
    old = AbiSnapshot(
        library="l",
        version="1",
        functions=[_function(s, is_inline=True) for s in symbols],
        cxx_source_names={CLIENT_BODY + r: "" for r in rows},
    )
    batch = Change(
        kind=ChangeKind.SYMBOL_RENAMED_BATCH,
        symbol="batch_rename:T→U",
        description="d",
        old_value="T::m, T::{op:eq}",
    )
    assert ClientCompiledBodies(old, set(exports)).lost_only_a_copy(batch) is lost


_BODY = {"kind": "CompoundStmt"}


@pytest.mark.parametrize(
    ("symbol", "fields", "children", "recorded"),
    [
        ("_Z1fv", {"inline": True}, [_BODY], True),
        ("_Z1fv", {"constexpr": True}, [_BODY], True),
        ("_Z1fv", {"inline": True}, [], False),
        ("_Z1fv", {}, [_BODY], False),
        ("_Z1fv", {"inline": True}, [_BODY, {"kind": "GNUInlineAttr"}], False),
        ("_Z1fv", {"inline": True}, [_BODY, {"kind": "DLLImportAttr"}], False),
        # A C name: a C client reads ``inline`` as "the library has the copy".
        ("f", {"inline": True}, [_BODY], False),
    ],
)
def test_the_reader_records_a_body_clients_compile(symbol, fields, children, recorded):
    node = {
        "kind": "FunctionDecl",
        "name": "f",
        "mangledName": symbol,
        "type": {"qualType": "int ()"},
        "loc": {"file": "/w/api.h", "line": 1},
        "inner": children,
        **fields,
    }
    root = {"kind": "TranslationUnitDecl", "inner": [node]}
    rows = {key for key, _, _ in source_name_entries(root)}
    assert (CLIENT_BODY + symbol in rows) is recorded
