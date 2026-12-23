# SPDX-License-Identifier: Apache-2.0
"""The disk observation keeps facts needed by later CastXML binding."""

from __future__ import annotations

import shutil
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from functools import partial
from pathlib import Path

import pytest

from abicheck.extract import header_surface
from abicheck.extract.headers.backend_protocol import HeaderParseRequest
from abicheck.extract.headers.castxml import backend as castxml_backend
from abicheck.extract.headers.castxml.backend import CastxmlBackend
from abicheck.model import Function
from abicheck.model.declaration_headers import declaring_header
from abicheck.model.header_observation import HeaderAstFields
from abicheck.model.header_surface_inputs import ExportTable
from abicheck.model.semantic_ir import SemanticIR
from abicheck.storage import header_observation_cache
from abicheck.storage.ast_cache_location import backend_cache_dir
from abicheck.storage.header_ast_cache import ast_acquisition_scope
from abicheck.storage.header_observation_cache import load_or_observe
from abicheck.storage.tu_parse_store import TuParseStore


@pytest.mark.integration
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

    cache = backend_cache_dir("header-observation-v3")
    (entry_path,) = cache.glob("*.json")
    store = TuParseStore(cache)
    payload = store.lookup(entry_path.stem)
    payload["fields"]["functions"] = {"tuple": [{"record": ["UnknownRecord", []]}]}
    store.publish(entry_path.stem, payload, ())

    assert observe().fields == cold.fields
    assert reads == 2
    assert observe().fields == cold.fields
    assert reads == 2


@pytest.mark.integration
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
        cache = backend_cache_dir("header-observation-v3")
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


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("functions", None),
        ("functions", {"tuple": [None]}),
        ("function_export_lookups", {"tuple": [None, None]}),
        # an inline-reach slot that bypassed the record decoder
        ("cxx_inline_reach", []),
        ("cxx_inline_reach", {"map": []}),
        ("cxx_inline_reach", "lib::f"),
    ],
)
def test_observation_rebuilds_invalid_field_shapes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, invalid: object
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    original = HeaderAstFields(
        functions=(Function(name="api", mangled="api", return_type="int"),),
        variables=(),
        types=(),
        enums=(),
        typedefs={},
        typedefs_qualified={},
        constants={},
        typedef_entity_ids={},
        constant_entity_ids={},
        semantic_ir=SemanticIR(),
    )
    key = "a" * 64
    acquire = partial(load_or_observe, key, cacheable=lambda: True)
    acquire(lambda: original)
    store = TuParseStore(backend_cache_dir("header-observation-v3"))
    payload = store.lookup(key)
    assert payload is not None
    payload["fields"][field] = invalid
    store.publish(key, payload, ())

    replacement = replace(original, functions=())
    assert acquire(lambda: replacement) == replacement
    assert acquire(lambda: original) == replacement


def test_waiting_observer_uses_the_entry_published_by_another_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    expected = HeaderAstFields(
        functions=(Function(name="api", mangled="api", return_type="int"),),
        variables=(),
        types=(),
        enums=(),
        typedefs={},
        typedefs_qualified={},
        constants={},
        typedef_entity_ids={},
        constant_entity_ids={},
        semantic_ir=SemanticIR(),
    )
    key = "b" * 64
    backend = header_observation_cache._CACHE_BACKEND
    store = TuParseStore(backend_cache_dir(backend))

    @contextmanager
    def wait_for_worker(lock_key: str):
        assert lock_key == f"ast:{backend}:{key}"
        store.publish(
            key,
            header_observation_cache._encode_observation(expected),
            (),
            compact=True,
        )
        yield

    monkeypatch.setattr(header_observation_cache, "single_flight", wait_for_worker)
    assert (
        load_or_observe(
            key,
            lambda: pytest.fail("the second worker normalized again"),
            cacheable=lambda: True,
        )
        == expected
    )


@pytest.mark.integration
def test_castxml_observation_refreshes_when_the_target_probe_recovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("castxml") is None or shutil.which("c++") is None:
        pytest.skip("needs CastXML and a C/C++ compiler")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    header = tmp_path / "api.h"
    header.write_text("struct Sample { int a; char b; };\n", encoding="utf-8")
    request = HeaderParseRequest(headers=[header], extra_includes=[], lang="c")
    backend = CastxmlBackend()
    triple: str | None = None
    monkeypatch.setattr(castxml_backend, "probe_target_triple", lambda *_args: triple)

    def size_fact():
        surface = header_surface.observe(backend.parse(request), producer=backend.name)
        (record,) = surface.fields.types
        return record.data_size_bits_fact

    assert not size_fact().is_present
    triple = "x86_64-linux-gnu"
    assert size_fact().is_present


@pytest.mark.integration
def test_shared_castxml_binding_normalizes_the_chosen_identity(tmp_path: Path) -> None:
    if shutil.which("castxml") is None or shutil.which("c++") is None:
        pytest.skip("needs CastXML and a C++ compiler")
    header = tmp_path / "api.h"
    header.write_text("int api(int value);\n", encoding="utf-8")
    request = HeaderParseRequest(
        headers=[header],
        extra_includes=[],
        lang="c++",
        exported_dynamic={"api"},
        public_header_paths=[str(header)],
    )
    backend = CastxmlBackend()
    with ast_acquisition_scope():
        parser = backend.parse(request)
        fields = header_surface.parse_header_ast_fields(parser, producer=backend.name)
        neutral = header_surface.observe(parser, producer=backend.name)
    assert fields.functions[0].mangled == "api"
    assert neutral.fields.functions[0].entity_id != fields.functions[0].entity_id
    assert (
        fields.semantic_ir
        == header_surface.bind(neutral, ExportTable.of({"api"}, ())).semantic_ir
    )


def test_native_vtable_cache_preserves_named_rows() -> None:
    from abicheck.model.native_record_layout import (
        NativeRecordLayout,
        VirtualTableGroup,
        VirtualTableSlot,
    )

    slot = VirtualTableSlot(0, "function", "_ZN1A1fEv", (("this_adjustment", 8),))
    table = VirtualTableGroup("itanium", 0, 2, (("A", 0),), (slot,))
    layout = NativeRecordLayout("cannot-pass-in-registers", (("V", 64),), (table,), 128)
    restored = header_observation_cache._decode(
        header_observation_cache._encode(layout)
    )
    assert restored == layout
    assert restored.vtable_groups[0].slots[0].target == slot.target
