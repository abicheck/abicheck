# SPDX-License-Identifier: Apache-2.0
"""A library's own installed header is not a system header.

Bug class ``scoping.dependency_usage_read_as_declaration``: presence of a system
header's name is a usage fact, so a header the library installs under a system
prefix beside its public one must not be taken for one. The real system headers
in the same tree must be.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.extract.declaration_provenance import apply_provenance
from abicheck.model import AbiSnapshot, RecordType
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.declaration_headers import HeaderAttributedMap
from abicheck.model.declarations import Function, Visibility
from abicheck.model.entities import EnumMember, EnumType
from abicheck.model.vocabulary import ScopeOrigin

SYSTEM, UNKNOWN, PUBLIC = (
    ScopeOrigin.SYSTEM_HEADER,
    ScopeOrigin.UNKNOWN,
    ScopeOrigin.PUBLIC_HEADER,
)

_CASES = [
    # (declared public header, declaring header, origin)
    ("/usr/include/foo/api.h", "/usr/include/foo/api.h", PUBLIC),
    ("/usr/include/foo/api.h", "/usr/include/foo/types.h", UNKNOWN),
    ("/usr/include/foo/api.h", "/usr/include/foo/detail/deep/t.h", UNKNOWN),
    ("/usr/local/include/foo/api.h", "/usr/local/include/foo/types.h", UNKNOWN),
    ("/pkg/usr/include/foo/api.h", "/pkg/usr/include/foo/types.h", UNKNOWN),
    ("/usr/include/foo/api.h", "/usr/include/stdint.h", SYSTEM),
    ("/usr/include/foo/api.h", "/usr/include/foobar/types.h", SYSTEM),
    ("/usr/include/foo/api.h", "/usr/include/x86_64-linux-gnu/bits/types.h", SYSTEM),
    ("/usr/include/foo/api.h", "/usr/include/c++/13/vector", SYSTEM),
    # The same package in another root is another file.
    ("/pkg/usr/include/foo/api.h", "/usr/include/foo/types.h", SYSTEM),
    # Installed flat: only the neighbours are in doubt.
    ("/usr/include/z.h", "/usr/include/zconf.h", UNKNOWN),
    ("/usr/include/z.h", "/usr/include/x86_64-linux-gnu/bits/types.h", SYSTEM),
    ("/usr/include/z.h", "/usr/include/c++/13/vector", SYSTEM),
    # Not under a system prefix at all.
    ("/work/include/api.h", "/usr/include/stdint.h", SYSTEM),
    ("/work/include/api.h", "/usr/include/foo/types.h", SYSTEM),
]


def _snapshot(declaring: str, *, declares: bool) -> AbiSnapshot:
    where = f"{declaring}:3"
    snapshot = AbiSnapshot(
        library="liba.so",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="anchor",
                mangled="anchor",
                return_type="int",
                visibility=Visibility.PUBLIC,
                is_extern_c=True,
            )
        ],
        types=[RecordType(name="T", kind="struct", size_bits=32, source_location=where)]
        if declares
        else [],
        enums=[EnumType(name="E", members=[EnumMember("A", 0)], source_location=where)]
        if declares
        else [],
    )
    typedefs = {"t": "int"} if declares else {}
    snapshot.declarations.typedefs = HeaderAttributedMap(
        typedefs, {name: frozenset({declaring}) for name in typedefs}
    )
    return snapshot


@pytest.mark.parametrize(("public", "declaring", "origin"), _CASES)
def test_origin_of_a_header_under_a_system_prefix(
    public: str, declaring: str, origin: ScopeOrigin
) -> None:
    snapshot = _snapshot(declaring, declares=True)
    apply_provenance(snapshot, [Path(public)])
    declared = snapshot.declarations
    assert declared.types[0].origin is origin
    assert declared.enums[0].origin is origin
    assert (snapshot.typedef_origins or {}).get("t", UNKNOWN) is origin


@pytest.mark.parametrize(("public", "declaring", "origin"), _CASES)
def test_a_deleted_name_is_removed_unless_a_system_header_declares_it(
    public: str, declaring: str, origin: ScopeOrigin
) -> None:
    old, new = (_snapshot(declaring, declares=d) for d in (True, False))
    for snapshot in (old, new):
        apply_provenance(snapshot, [Path(public)])
    result = compare(old, new)
    kinds = [c.kind for c in (*result.changes, *result.out_of_surface_changes)]
    removed = 0 if origin is SYSTEM else 1
    assert kinds.count(ChangeKind.TYPEDEF_REMOVED) == removed
    assert kinds.count(ChangeKind.TYPE_REMOVED) == 2 * removed
