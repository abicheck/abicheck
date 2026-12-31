# SPDX-License-Identifier: Apache-2.0
"""The disk observation keeps facts needed by later CastXML binding."""

from __future__ import annotations

import importlib
import os
import pickle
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
from abicheck.model.frozen_mapping import FrozenMapping
from abicheck.model.header_observation import HeaderAstFields
from abicheck.model.header_surface_inputs import ExportTable
from abicheck.model.inline_reach import InlineReach
from abicheck.model.semantic_ir import SemanticIR
from abicheck.storage import header_observation_cache
from abicheck.storage.ast_cache_location import ast_cache_entry_path, backend_cache_dir
from abicheck.storage.header_ast_cache import ast_acquisition_scope
from abicheck.storage.header_observation_cache import load_or_observe

#: What a stored entry does, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")


def _entries() -> list[Path]:
    return list(
        backend_cache_dir(header_observation_cache._CACHE_BACKEND).glob("*.pickle")
    )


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

    (entry_path,) = _entries()
    entry_path.write_bytes(entry_path.read_bytes()[:-20])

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
        assert bool(_entries()) is shared
        exports = ExportTable.of({"api"}, ())
        surface = header_surface.observe(backend.parse(request), producer=backend.name)
        oracle = header_surface.bind(surface, exports)
        assert first == oracle

        (fn,) = first.functions
        fn.params[0].name = "member-specific"
        second = member()

    assert second == oracle
    assert second.functions[0].params[0].name == "value"


def _malformed_ir(occurrences: object) -> SemanticIR:
    """An IR as damaged bytes restore it, past ``__post_init__``."""
    ir = SemanticIR()
    object.__setattr__(ir, "occurrences", occurrences)
    return ir


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("functions", None),
        ("functions", (None,)),
        ("function_export_lookups", (None, None)),
        ("semantic_ir", {}),
        ("semantic_ir", _malformed_ir(None)),
        ("semantic_ir", _malformed_ir({})),
        ("semantic_ir", _malformed_ir(FrozenMapping({"key": None}))),
        ("cxx_inline_reach", []),
        ("cxx_inline_reach", "lib::f"),
        # a value of the right type whose own fields are malformed
        ("cxx_inline_reach", InlineReach(("lib::f",), ())),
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
    (entry,) = _entries()
    entry.write_bytes(
        b"".join(
            header_observation_cache._encode_observation(
                replace(original, **{field: invalid})
            )
        )
    )

    replacement = replace(original, functions=())
    assert acquire(lambda: replacement) == replacement
    assert acquire(lambda: original) == replacement


def test_observation_rebuilds_after_a_decodable_byte_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    symbol = "observation_integrity_canary"
    expected = HeaderAstFields(
        functions=(Function(name=symbol, mangled=symbol, return_type="int"),),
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
    acquire = partial(load_or_observe, "c" * 64, cacheable=lambda: True)
    acquire(lambda: expected)
    (entry,) = _entries()
    damaged = bytearray(entry.read_bytes())
    damaged[damaged.index(symbol.encode())] ^= 1
    assert (
        header_observation_cache._decode_observation(bytes(damaged)).functions[0].name
        != symbol
    )
    entry.write_bytes(damaged)
    assert acquire(lambda: expected) == expected
    assert acquire(lambda: pytest.fail("rebuilt entry was not reused")) == expected


class _Payload:
    def __init__(self, function: object, *args: object) -> None:
        self.call = (function, args)

    def __reduce__(self) -> tuple[object, ...]:
        return self.call


@pytest.mark.parametrize(
    "payload",
    [
        _Payload(os.mkdir, "PROOF"),
        _Payload(eval, "__import__('os').mkdir('PROOF')"),
        # a function of the model layer is no value type either
        _Payload(importlib.import_module("abicheck.model.identity").replace, 1),
    ],
)
def test_an_entry_can_name_model_values_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: object
) -> None:
    monkeypatch.chdir(tmp_path)
    data = pickle.dumps(payload)
    with pytest.raises(pickle.UnpicklingError, match="not a model value type"):
        header_observation_cache._decode_observation(data)
    assert not (tmp_path / "PROOF").exists()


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
    entry = ast_cache_entry_path(key, backend, ".pickle")

    @contextmanager
    def wait_for_worker(lock_key: str):
        assert lock_key == f"ast:{backend}:{key}"
        entry.write_bytes(
            b"".join(header_observation_cache._encode_observation(expected))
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
