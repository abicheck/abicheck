# SPDX-License-Identifier: Apache-2.0
"""The disk observation keeps facts needed by later CastXML binding."""

from __future__ import annotations

import shutil
from contextlib import nullcontext
from pathlib import Path

import pytest

from abicheck.extract import header_surface
from abicheck.extract.headers.backend_protocol import HeaderParseRequest
from abicheck.extract.headers.castxml.backend import CastxmlBackend
from abicheck.model.declaration_headers import declaring_header
from abicheck.model.header_surface_inputs import ExportTable
from abicheck.storage.ast_cache_location import backend_cache_dir
from abicheck.storage.header_ast_cache import ast_acquisition_scope
from abicheck.storage.tu_parse_store import TuParseStore


def test_warm_castxml_observation_preserves_binding_and_repairs_invalid_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("castxml") is None or shutil.which("c++") is None:
        pytest.skip("needs CastXML and a C++ compiler")

    cache_root = str(tmp_path / "cache")
    monkeypatch.setenv("XDG_CACHE_HOME", cache_root)
    monkeypatch.setenv("LOCALAPPDATA", cache_root)
    header = tmp_path / "api.hpp"
    header.write_text(
        "struct Base { int value; };\n"
        "namespace lib {\n"
        "struct Derived : Base { int member(int) const; };\n"
        "using Value = Derived;\n"
        "enum class Color { red, blue };\n"
        "extern Color selected;\n"
        "}\n"
        'extern "C" long c_entry(long);\n',
        encoding="utf-8",
    )
    backend = CastxmlBackend()
    request = HeaderParseRequest(
        headers=[header],
        extra_includes=[],
        lang="c++",
        public_header_paths=[str(header)],
    )
    reads = 0
    normalize = header_surface._normalized

    def count_reads(parser, producer):
        nonlocal reads
        reads += 1
        return normalize(parser, producer)

    monkeypatch.setattr(header_surface, "_normalized", count_reads)

    def observe():
        return header_surface.observe(backend.parse(request), producer=backend.name)

    cold = observe()
    warm = observe()
    assert reads == 1
    assert warm.fields == cold.fields
    alias = "lib::Value"
    assert declaring_header(warm.fields.typedefs_qualified, alias) == str(header)
    (derived,) = (record for record in warm.fields.types if record.name == "Derived")
    assert derived.cxx_direct_bases_fact.value
    assert any(
        base.identity.endswith("Base") for base in derived.cxx_direct_bases_fact.value
    )
    exports = ExportTable.of({"c_entry"}, ())
    bound = header_surface.bind(warm, exports)
    entry = next(fn for fn in bound.functions if fn.name == "c_entry")
    assert entry.binary_exported_fact.value is True

    cache = backend_cache_dir("header-observation-v1")
    (entry_path,) = cache.glob("*.json")
    store = TuParseStore(cache)
    payload = store.lookup(entry_path.stem)
    payload["fields"]["functions"] = {"tuple": [{"record": ["UnknownRecord", []]}]}
    store.publish(entry_path.stem, payload, ())

    assert observe().fields == cold.fields
    assert reads == 2
    assert observe().fields == cold.fields
    assert reads == 2


@pytest.mark.parametrize("shared", [False, True])
def test_bound_castxml_members_keep_their_own_mutable_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shared: bool
) -> None:
    if shutil.which("castxml") is None or shutil.which("c++") is None:
        pytest.skip("needs CastXML and a C/C++ compiler")
    cache_root = str(tmp_path / "cache")
    monkeypatch.setenv("XDG_CACHE_HOME", cache_root)
    monkeypatch.setenv("LOCALAPPDATA", cache_root)
    header = tmp_path / "api.h"
    header.write_text("int api(int value);\n", encoding="utf-8")
    request = HeaderParseRequest(
        headers=[header],
        extra_includes=[],
        lang="c",
        exported_dynamic={"api"},
        public_header_paths=[str(header)],
    )
    backend = CastxmlBackend()

    def member():
        return header_surface.parse_header_ast_fields(
            backend.parse(request), producer=backend.name
        )

    context = ast_acquisition_scope() if shared else nullcontext()
    with context:
        first = member()
        cache = backend_cache_dir("header-observation-v1")
        assert bool(list(cache.glob("*.json"))) is shared
        exports = ExportTable.of({"api"}, ())
        surface = header_surface.observe(backend.parse(request), producer=backend.name)
        oracle = header_surface.bind(surface, exports)
        assert first == oracle

        (fn,) = first.functions
        fn.params[0].name = "member-specific"
        second = member()

    assert second == oracle
    assert second.functions[0].params[0].name == "value"
