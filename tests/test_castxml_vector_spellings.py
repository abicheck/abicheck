"""castxml vector types joined from the clang AST (typedef, field, param, return).

Oracles are hand-computed: ``float x8`` is 8 * 4 = 32 bytes, ``char x32`` is
32 bytes, ``float x4`` is 16 bytes. The spelling is the one the DWARF path records
(``T __attribute__((vector_size(N)))``), so both backends agree on one type.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest

from abicheck.extract import cache_dep_manifest
from abicheck.extract.cache_dep_manifest import DepManifest
from abicheck.extract.headers.castxml.context import PACK_CALLBACK_RETURNS_ATTR
from abicheck.extract.headers.castxml.vector_join import (
    VECTOR_SIDECAR_BACKEND,
    _valid_sidecar,
    castxml_c_abi_metadata,
    join_vector_spellings,
)
from abicheck.extract.headers.castxml.vector_spellings import (
    VECTOR_SPELLINGS_ATTR,
    castxml_declaration_keys,
    clang_vector_spellings,
    deferred_type_spellings,
    has_owned_unary_transforms,
    has_vector_nodes,
    parse_vector_qualtype,
    resolve_vector_spellings,
    restore_deferred_type_spellings,
    with_vector_spellings,
)
from abicheck.extract.headers.clang.pack_index_callback_returns import (
    clang_pack_callback_returns,
)

_F8 = "float __attribute__((vector_size(32)))"
_C32 = "char __attribute__((vector_size(32)))"


def test_dependency_unary_transform_reuses_an_available_compiler_ast() -> None:
    root = Element("CastXML")
    dependency = "/sys/include/traits.hpp"
    root.extend(
        [
            Element("File", id="f", name=dependency),
            Element("Typedef", id="t", name="Alias", type="u", file="f"),
            Element("Unimplemented", id="u", type_class="UnaryTransform"),
        ]
    )
    assert not has_vector_nodes(root, include_unary=False)
    assert not has_owned_unary_transforms(root, lambda f: f == dependency)
    assert has_owned_unary_transforms(root, lambda _: False)
    ast = {
        "inner": [
            {
                "kind": "TypeAliasDecl",
                "name": "Alias",
                "inner": [
                    {
                        "kind": "UnaryTransformType",
                        "inner": [{}, {"type": {"qualType": "short"}}],
                    }
                ],
            }
        ]
    }
    spellings = deferred_type_spellings(root, ast)
    assert spellings == {"u": "short"}
    assert VECTOR_SPELLINGS_ATTR not in root.attrib
    restored = restore_deferred_type_spellings(root, spellings)
    assert json.loads(restored.attrib[VECTOR_SPELLINGS_ATTR]) == spellings
    root.append(Element("Field", name="member", type="t", file="public"))
    assert has_owned_unary_transforms(root, lambda f: f == dependency)


# ── clang qualType parsing (unit) ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("qual_type", "spelled"),
    [
        ("__attribute__((__vector_size__(8 * sizeof(float)))) float", _F8),
        ("__attribute__((__vector_size__(32 * sizeof(char)))) char", _C32),
        ("__attribute__((__vector_size__(32))) float", _F8),
        ("__attribute__((ext_vector_type(8))) float", _F8),
    ],
    ids=["lanes_float", "lanes_char", "literal_bytes", "ext_vector_type"],
)
def test_clang_vector_qualtype_is_spelled_with_total_bytes(
    qual_type: str, spelled: str
) -> None:
    assert parse_vector_qualtype(qual_type) == spelled


@pytest.mark.parametrize(
    "qual_type",
    [
        "float[8]",
        "int",
        "__attribute__((__vector_size__(8 * sizeof(__float128)))) __float128",
    ],
    ids=["plain_array", "fundamental", "unknown_element"],
)
def test_non_vector_or_unknown_element_has_no_spelling(qual_type: str) -> None:
    assert parse_vector_qualtype(qual_type) is None


# ── clang declaration keys (unit) ────────────────────────────────────────────


def _first_keys(root):
    return {node: found[0] for node, found in castxml_declaration_keys(root).items()}


def _clang_tree() -> dict:
    """A clang AST: a typedef, an inline field, an inline parameter, and a typedef field."""
    vec = "__attribute__((__vector_size__(8 * sizeof(float)))) float"
    return {
        "kind": "TranslationUnitDecl",
        "inner": [
            {"kind": "TypedefDecl", "name": "f8", "type": {"qualType": vec}},
            {
                "kind": "RecordDecl",
                "name": "Pack",
                "inner": [
                    {"kind": "FieldDecl", "name": "v", "type": {"qualType": vec}},
                    {"kind": "FieldDecl", "name": "t", "type": {"qualType": "f8"}},
                ],
            },
            {
                "kind": "FunctionDecl",
                "name": "take",
                "inner": [
                    {
                        "kind": "ParmVarDecl",
                        "name": "x",
                        "type": {"qualType": vec},
                    },
                ],
            },
        ],
    }


def test_clang_keys_cover_typedef_inline_field_and_param() -> None:
    keys = clang_vector_spellings(_clang_tree())
    assert keys["typedef:f8"] == _F8
    assert keys["field:Pack::v"] == _F8
    assert keys["param:take#0"] == _F8


def test_typedef_named_field_is_not_keyed_separately() -> None:
    # ``f8 t;`` is spelled through the typedef name, so it needs no field key.
    keys = clang_vector_spellings(_clang_tree())
    assert "field:Pack::t" not in keys


# ── castxml vector nodes and the join (unit) ─────────────────────────────────


def _castxml_root() -> Element:
    """castxml XML for the typedef, inline field and inline parameter declarations."""
    root = Element("GCC_XML")
    root.append(Element("Namespace", id="_1", name="::"))
    root.append(Element("Unimplemented", id="_19", type_class="Vector"))
    root.append(Element("Typedef", id="_7", name="f8", type="_19", context="_1"))
    root.append(Element("Struct", id="_10", name="Pack", context="_1"))
    root.append(Element("Field", id="_23", name="v", type="_19", context="_10"))
    root.append(Element("Unimplemented", id="_26", type_class="Vector"))
    fn = Element("Function", id="_13", name="take", context="_1", returns="_30")
    # castxml lists a function's parameters as child <Argument> elements.
    fn.append(Element("Argument", id="_40", name="x", type="_26"))
    root.append(fn)
    return root


def _castxml_with_param() -> Element:
    root = Element("GCC_XML")
    root.append(Element("Namespace", id="_1", name="::"))
    root.append(Element("Unimplemented", id="_26", type_class="Vector"))
    fn = Element("Function", id="_13", name="take", context="_1", returns="_99")
    fn.append(Element("Argument", id="_40", name="x", type="_26"))
    root.append(fn)
    return root


def test_castxml_vector_nodes_are_keyed_by_their_declaration() -> None:
    keys = _first_keys(_castxml_with_param())
    assert keys == {"_26": "param:take#0"}


def test_typedef_and_shared_inline_field_resolve_to_one_node() -> None:
    root = _castxml_root()
    keys = _first_keys(root)
    # The typedef claims node _19; the inline field shares it, so it is one key.
    assert keys["_19"] == "typedef:f8"


def test_resolve_maps_nodes_and_leaves_the_parsed_tree_unwritten() -> None:
    root = _castxml_root()
    before = dict(root.attrib)
    resolved = resolve_vector_spellings(root, _clang_tree())
    assert resolved["_19"] == _F8
    assert dict(root.attrib) == before
    assert VECTOR_SPELLINGS_ATTR not in root.attrib


def test_carried_root_shares_children_and_holds_the_mapping() -> None:
    root = _castxml_root()
    carried = with_vector_spellings(root, {"_19": _F8})
    assert carried is not root
    assert list(carried) == list(root)
    assert has_vector_nodes(carried)
    assert VECTOR_SPELLINGS_ATTR in carried.attrib


def test_vector_node_without_a_clang_declaration_stays_unresolved() -> None:
    root = _castxml_with_param()
    clang = {"kind": "TranslationUnitDecl", "inner": []}
    resolved = resolve_vector_spellings(root, clang)
    assert "_26" not in resolved


# ── sidecar validity (unit) ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "not a dict",
        {},
        {"spellings": "not a dict"},
        {"spellings": {"_1": 7}},
        {"spellings": {1: "float"}},
        # Written before the function-type convention map existed: a miss.
        {"spellings": {"_19": _F8}},
        {
            "spellings": {"_19": _F8},
            "function_cc": {"_35": 7},
            "pack_callback_returns": {},
        },
        {"spellings": {"_19": _F8}, "function_cc": {}},
        {
            "spellings": {"_19": _F8},
            "function_cc": {},
            "pack_callback_returns": {"make": 0},
        },
    ],
    ids=[
        "none",
        "str",
        "empty",
        "non_dict_spellings",
        "non_str_value",
        "non_str_key",
        "pre_convention_sidecar",
        "non_str_convention",
        "pre_pack_callback_sidecar",
        "non_str_pack_callback_return",
    ],
)
def test_malformed_sidecar_is_not_a_hit(payload: object) -> None:
    assert _valid_sidecar(payload) is None


def test_well_formed_sidecar_is_a_hit() -> None:
    payload = {
        "spellings": {"_19": _F8},
        "function_cc": {"_35": "ms_abi"},
        "pack_callback_returns": {"make": "int (*)(char) noexcept"},
        "c_abi_metadata": {},
    }
    assert _valid_sidecar(payload) == (
        {"_19": _F8},
        {"_35": "ms_abi"},
        {"make": "int (*)(char) noexcept"},
        {},
    )


# ── sidecar hit / miss / corrupt through the join (unit, hermetic) ───────────


class _FakeStore:
    """A one-entry store. A seeded payload gets an empty dependency manifest
    beside its entry, as a real publish of a dependency-free parse would."""

    def __init__(self, payload: object = None) -> None:
        self.payload = payload
        self.published: list[object] = []
        self.root = Path(tempfile.mkdtemp(prefix="vj-store-"))
        if payload is not None:
            cache_dep_manifest.write_sidecar(self.path("k"), DepManifest())

    def path(self, key: str) -> Path:
        return self.root / "entry.json"

    def lookup(self, key: str, memo: object = None) -> object:
        return self.payload

    def publish(
        self, key: str, payload: object, deps: object, memo: object = None
    ) -> None:
        self.published.append(payload)
        self.payload = payload

    def evict(self, key: str) -> None:
        self.payload = None


def _join(monkeypatch: pytest.MonkeyPatch, store: _FakeStore, calls: list[int]):
    import abicheck.extract.headers.castxml.vector_join as vj

    monkeypatch.setattr(vj, "ast_cache_store", lambda key, backend: store)

    def fake_clang(*args: object, **kwargs: object) -> tuple[dict, None, bool]:
        calls.append(1)
        return _clang_tree(), None, False

    monkeypatch.setattr(vj, "clang_header_dump", fake_clang)
    root = _castxml_root()
    return join_vector_spellings(
        root,
        "key-1",
        headers=[],
        extra_includes=[],
        compiler="c++",
        gcc_path=None,
        gcc_prefix=None,
        gcc_options=None,
        gcc_option_tokens=(),
        sysroot=None,
        nostdinc=False,
        lang=None,
        extra_hash_dirs=(),
    )


def test_sidecar_hit_skips_clang(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    callback_returns = {"make": "int (*)(char) noexcept"}
    store = _FakeStore(
        {
            "spellings": {"_19": _F8},
            "function_cc": {},
            "pack_callback_returns": callback_returns,
            "c_abi_metadata": {"clang_sysv_vector_return_register_bytes:entry": "32"},
        }
    )
    root = _join(monkeypatch, store, calls)
    assert calls == []
    assert root.get(VECTOR_SPELLINGS_ATTR) is not None
    assert json.loads(root.get(PACK_CALLBACK_RETURNS_ATTR, "{}")) == callback_returns
    assert castxml_c_abi_metadata(root) == {
        "clang_sysv_vector_return_register_bytes:entry": "32"
    }


def test_missing_sidecar_runs_clang_and_publishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []
    store = _FakeStore(None)
    _join(monkeypatch, store, calls)
    assert calls == [1]
    assert store.published == [
        {
            "spellings": {"_19": _F8, "_26": _F8},
            "function_cc": {},
            "pack_callback_returns": {},
            "c_abi_metadata": {},
        }
    ]


def test_corrupt_sidecar_is_a_miss_that_reruns_clang(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []
    store = _FakeStore(
        {"spellings": {"_19": 7}, "function_cc": {}, "pack_callback_returns": {}}
    )
    _join(monkeypatch, store, calls)
    assert calls == [1]
    assert store.published == [
        {
            "spellings": {"_19": _F8, "_26": _F8},
            "function_cc": {},
            "pack_callback_returns": {},
            "c_abi_metadata": {},
        }
    ]


def test_sidecar_namespace_is_distinct_from_the_xml_entry() -> None:
    assert VECTOR_SIDECAR_BACKEND != "castxml"


def test_pack_callback_returns_require_global_c_linkage_and_agreeing_declarations() -> (
    None
):
    selected = {
        "kind": "TypeAliasDecl",
        "name": "Selected",
        "type": {"desugaredQualType": "long"},
        "inner": [{"kind": "PackIndexingType"}],
    }

    def function(name, spelling="auto () -> void (*)(api::Selected) noexcept", **extra):
        return {
            "kind": "FunctionDecl",
            "name": name,
            "type": {"qualType": spelling},
            **extra,
        }

    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            {"kind": "NamespaceDecl", "name": "api", "inner": [selected]},
            function("cpp_only"),
            {
                "kind": "LinkageSpecDecl",
                "language": "C",
                "inner": [
                    function("changed"),
                    function("partly_observed"),
                    function("partly_observed", "auto () -> void (*)(long) noexcept"),
                    function("retargeted", inner=[{"kind": "AsmLabelAttr"}]),
                    {
                        "kind": "NamespaceDecl",
                        "name": "internal",
                        "inner": [function("namespaced")],
                    },
                ],
            },
        ],
    }
    assert clang_pack_callback_returns(root) == {"changed": "void (*)(long) noexcept"}


# ── inline vector returns, overloads, clang launch failure (unit) ─────────────


def test_inline_vector_return_is_keyed_and_spelled() -> None:
    # The return qualType carries its own ``__attribute__((...))`` parentheses.
    vec = "__attribute__((__vector_size__(8 * sizeof(float)))) float"
    clang = {
        "kind": "TranslationUnitDecl",
        "inner": [
            {
                "kind": "FunctionDecl",
                "name": "mk",
                "type": {"qualType": f"{vec} (float)"},
            },
        ],
    }
    assert clang_vector_spellings(clang)["return:mk"] == _F8


def test_overloads_with_inline_vector_params_get_distinct_keys() -> None:
    def overload(mangled: str, elem: str) -> dict:
        vec = f"__attribute__((__vector_size__(4 * sizeof({elem})))) {elem}"
        return {
            "kind": "FunctionDecl",
            "name": "ov",
            "mangledName": mangled,
            "inner": [{"kind": "ParmVarDecl", "name": "p", "type": {"qualType": vec}}],
        }

    clang = {
        "kind": "TranslationUnitDecl",
        "inner": [overload("_Z2ovDv4_f", "float"), overload("_Z2ovDv4_i", "int")],
    }
    keys = clang_vector_spellings(clang)
    assert keys["param:_Z2ovDv4_f#0"] == "float __attribute__((vector_size(16)))"
    assert keys["param:_Z2ovDv4_i#0"] == "int __attribute__((vector_size(16)))"


def test_castxml_overloads_key_by_mangled_name() -> None:
    root = Element("GCC_XML")
    root.append(Element("Namespace", id="_1", name="::"))
    for fn_id, mangled, arg_id in (
        ("_13", "_Z2ovDv4_f", "_16"),
        ("_14", "_Z2ovDv4_i", "_17"),
    ):
        root.append(Element("Unimplemented", id=arg_id, type_class="Vector"))
        fn = Element("Function", id=fn_id, name="ov", mangled=mangled, context="_1")
        fn.append(Element("Argument", id=f"{arg_id}a", name="p", type=arg_id))
        root.append(fn)
    keys = _first_keys(root)
    assert keys == {"_16": "param:_Z2ovDv4_f#0", "_17": "param:_Z2ovDv4_i#0"}


def test_clang_launch_failure_leaves_vectors_unresolved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import abicheck.extract.headers.castxml.vector_join as vj
    from abicheck.extract.extraction_limitations import join_gaps as vj_join_gaps

    tmp_root = tmp_path

    class _Store:
        published: list[object] = []

        def path(self, key: str) -> Path:
            return tmp_root / "entry.json"

        def lookup(self, key: str, memo: object = None) -> object:
            return None

        def publish(
            self, key: str, payload: object, deps: object, memo: object = None
        ) -> None:
            self.published.append(payload)

    store = _Store()
    monkeypatch.setattr(vj, "ast_cache_store", lambda key, backend: store)

    def launch_fails(*args: object, **kwargs: object) -> None:
        raise OSError("clang vanished")

    monkeypatch.setattr(vj, "clang_header_dump", launch_fails)
    root = _castxml_root()
    returned = vj.join_vector_spellings(
        root,
        "key-os",
        headers=[],
        extra_includes=[],
        compiler="c++",
        gcc_path=None,
        gcc_prefix=None,
        gcc_options=None,
        gcc_option_tokens=(),
        sysroot=None,
        nostdinc=False,
        lang=None,
        extra_hash_dirs=(),
    )
    # The vectors stay as castxml wrote them, on a copy that names the failed
    # join so the snapshot reads the gap instead of an empty clean spelling.
    assert [el.get("id") for el in returned] == [el.get("id") for el in root]
    assert len(vj_join_gaps(returned)) == 1
    assert store.published == []
