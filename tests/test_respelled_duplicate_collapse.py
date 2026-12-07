"""ADR-097 step 3: re-binding a neutral castxml surface collapses the
dependency overloads that the chosen spellings put under one key, as the
export-bound parse does.

A dependency header (under a system include path, outside the public set)
declares C-style overloads that differ only in cv-qualification. castxml
guesses a distinct C++ mangling for each; a binary exporting only the bare
name gives both the bare spelling, and the export-bound parse keeps one
record (``duplicate_declarations``). The oracle is that parse; the rebound
surface must match it field for field under every export table, including
the ones where no collapse happens.
"""

from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

import pytest

from abicheck.extract.header_ast_fields import (
    HeaderAstFields,
    _normalize_header_ast_fields,
    _parse_header_ast_legacy,
)
from abicheck.extract.header_surface import observe, rebind_fields
from abicheck.extract.headers.backend_protocol import HeaderParseRequest
from abicheck.extract.headers.castxml.backend import CastxmlBackend
from abicheck.extract.headers.castxml.duplicate_declarations import (
    benign_duplicate_drops,
    key_sharing_indexes,
)
from abicheck.model import Function
from abicheck.model.header_surface_inputs import ExportTable

pytestmark = pytest.mark.integration

_DEP = """#pragma once
char *dep_find(char *s, int c);
const char *dep_find(const char *s, int c);
int dep_other(int);
"""

_API = """#pragma once
#include <dep.h>
int api_call(int);
"""

#: Bookkeeping that records the linker spelling the parse chose.
_BOOKKEEPING = {"function_export_lookups", "variable_export_lookups"}


def _parse(api: Path, sysinc: Path, exports: ExportTable) -> object:
    return CastxmlBackend().parse(
        HeaderParseRequest(
            headers=[api],
            extra_includes=[api.parent, sysinc],
            lang="c++",
            exported_dynamic=set(exports.dynamic),
            exported_static=set(exports.static),
            public_header_paths=[str(api)],
            no_binary_evidence=exports.no_binary_evidence,
        )
    )


def _oracle(api: Path, sysinc: Path, exports: ExportTable) -> HeaderAstFields:
    fields = _parse_header_ast_legacy(_parse(api, sysinc, exports), "castxml")  # type: ignore[arg-type]
    return dataclasses.replace(
        fields, semantic_ir=_normalize_header_ast_fields(fields, producer="castxml")
    )


@pytest.mark.skipif(shutil.which("castxml") is None, reason="castxml not installed")
@pytest.mark.parametrize(
    "exported",
    [
        (),
        ("dep_find",),
        ("dep_find", "dep_other", "_Z8api_calli"),
        ("_Z8dep_findPci",),
        ("_Z8dep_findPci", "dep_find"),
    ],
)
def test_rebound_surface_collapses_like_the_bound_parse(
    tmp_path: Path, exported: tuple[str, ...]
) -> None:
    sysinc = tmp_path / "sysroot" / "usr" / "include"
    sysinc.mkdir(parents=True)
    (sysinc / "dep.h").write_text(_DEP)
    proj = tmp_path / "proj"
    proj.mkdir()
    api = proj / "api.h"
    api.write_text(_API)

    exports = ExportTable.of(exported, ())
    neutral = observe(_parse(api, sysinc, ExportTable()), producer="castxml")
    rebound = rebind_fields(neutral.fields, exports, "castxml")
    oracle = _oracle(api, sysinc, exports)
    differences = [
        f.name
        for f in dataclasses.fields(HeaderAstFields)
        if f.name not in _BOOKKEEPING
        and getattr(rebound, f.name) != getattr(oracle, f.name)
    ]
    assert differences == []


def test_key_sharing_indexes_is_exactly_the_meeting_declarations() -> None:
    keys = [
        frozenset({"a", "x"}),
        frozenset({"b"}),
        frozenset({"x"}),
        frozenset({"c", "b"}),
    ]
    assert key_sharing_indexes(keys) == {0, 1, 2, 3}
    assert key_sharing_indexes([frozenset({"a"}), frozenset({"b"})]) == set()


@pytest.mark.parametrize(
    ("dependency", "expected"),
    [((True, True), {1}), ((True, False), set()), ((False, True), set())],
)
def test_only_an_all_dependency_group_collapses(dependency, expected) -> None:
    funcs = [
        Function(name="f", mangled="f", return_type="char *"),
        Function(name="f", mangled="f", return_type="const char *"),
    ]
    assert benign_duplicate_drops(funcs, lambda i: dependency[i]) == expected
