# SPDX-License-Identifier: Apache-2.0
"""Unit tests for castxml's clang-semantics join and the generation-46 noexcept migration.

The integration oracle is ``tests/test_noexcept_header_backends.py``; these
pin the pieces it rests on without a compiler: the clang ``noexcept`` map's
keys, the per-function rule (clang's reading, else unknown in a file that can
spell one, else castxml's value), and the load migration of an older castxml
baseline.
"""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement

import pytest

from abicheck.extract.headers.castxml.callable_alias_suffixes import (
    callable_alias_candidates,
    decode_callable_alias_suffixes,
    resolve_callable_alias_evidence,
)
from abicheck.extract.headers.castxml.callback_noexcept import resolve_callback_noexcept
from abicheck.extract.headers.castxml.clang_semantics import (
    SEMANTICS_ATTR,
    CastxmlClangSemantics,
    load_clang_semantics,
    valid_semantics_sidecar,
)
from abicheck.extract.headers.castxml.clang_semantics_join import (
    clang_noexcept_map,
    join_clang_semantics,
    special_member_key,
)
from abicheck.storage.castxml_noexcept_migration import migrate_castxml_noexcept


def _fn(
    kind: str, name: str, qual: str, mangled: str | None = None, **kw: object
) -> dict:
    node: dict = {"kind": kind, "name": name, "type": {"qualType": qual}, **kw}
    if mangled:
        node["mangledName"] = mangled
    return node


def _record(name: str, *members: dict) -> dict:
    return {"kind": "CXXRecordDecl", "name": name, "inner": list(members)}


def test_callback_join_requires_consistent_evidence_per_parameter() -> None:
    xml = Element("CastXML")
    SubElement(xml, "FunctionType", id="f")
    SubElement(xml, "PointerType", id="p", type="f")
    fn = SubElement(
        xml, "Function", id="fn", file="local", name="install", mangled="install"
    )
    for _ in range(3):
        SubElement(fn, "Argument", type="p")
    other = SubElement(xml, "Function", id="other", file="included", name="other")
    SubElement(other, "Argument", type="p")

    def declaration(mangled: str | None, first: str) -> dict:
        return _fn(
            "FunctionDecl",
            "install",
            "void ()",
            mangled,
            inner=[
                {"kind": "ParmVarDecl", "type": {"qualType": spelling}}
                for spelling in (first, "int (*)(int) noexcept(false)", "Callback")
            ],
        )

    clang = {
        "inner": [
            None,
            declaration(None, "int (*)(int) noexcept"),
            declaration("install", "int (*)(int) noexcept"),
            declaration("install", "int (*)(int)"),
        ]
    }
    assert resolve_callback_noexcept(xml, clang, {"local"}, None) == {"fn:1": False}


def test_clang_map_reads_each_specification_by_mangled_and_special_member_key() -> None:
    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _fn("FunctionDecl", "f", "void () noexcept", "_Z1fv"),
            _fn("FunctionDecl", "g", "void () noexcept(false)", "_Z1gv"),
            _fn("FunctionDecl", "h", "void (int)", "_Z1hi"),
            {
                "kind": "NamespaceDecl",
                "name": "ns",
                "inner": [
                    _record(
                        "S",
                        _record("S"),  # the injected class name
                        _fn(
                            "CXXDestructorDecl",
                            "~S",
                            "void () noexcept",
                            "_ZN2ns1SD1Ev",
                        ),
                        _fn(
                            "CXXConstructorDecl",
                            "S",
                            "void (int) noexcept",
                            inner=[{"kind": "ParmVarDecl", "name": "n"}],
                        ),
                        _fn("CXXConstructorDecl", "S", "void ()", isImplicit=True),
                    )
                ],
            },
        ],
    }
    assert clang_noexcept_map(root) == {
        "_Z1fv": True,
        "_Z1gv": False,
        "_Z1hi": False,
        "fn:f#0": True,
        "fn:g#0": False,
        "fn:h#0": False,  # a FunctionDecl's arity is its ParmVarDecl children
        "_ZN2ns1SD1Ev": True,
        "dtor:ns::S": True,
        "ctor:ns::S#1": True,
    }


def test_same_arity_constructors_that_disagree_are_unknown() -> None:
    parm = [{"kind": "ParmVarDecl", "name": "x"}]
    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            _record(
                "R",
                _fn("CXXConstructorDecl", "R", "void (int) noexcept", inner=parm),
                _fn("CXXConstructorDecl", "R", "void (double)", inner=parm),
            )
        ],
    }
    assert "ctor:R#1" not in clang_noexcept_map(root)


@pytest.mark.parametrize(
    ("tag", "cls", "params", "key"),
    [
        ("Destructor", "ns::S", [], "dtor:ns::S"),
        ("Constructor", "ns::S", ["a", "b"], "ctor:ns::S#2"),
        ("Method", "ns::S", [], ""),
        ("Constructor", "", [], ""),
    ],
)
def test_special_member_key(tag: str, cls: str, params: list[str], key: str) -> None:
    assert special_member_key(tag, cls, params) == key


@pytest.mark.parametrize(
    ("joined", "file", "artificial", "expected"),
    [
        ({"_Z1fv": True}, "/i/api.h", False, True),  # clang's reading wins
        ({"_Z1fv": False}, "/i/api.h", False, False),
        ({}, "/i/api.h", False, None),  # file spells one, join silent: unknown
        (None, "/i/api.h", False, None),  # no join at all: unknown
        (None, "/i/other.h", False, False),  # file spells none: castxml's value
        # compiler-generated: castxml does not say what was deduced
        (None, "/i/api.h", True, None),
    ],
)
def test_function_noexcept_rule(
    joined: dict[str, bool] | None, file: str, artificial: bool, expected: bool | None
) -> None:
    sem = CastxmlClangSemantics(noexcept=joined, mention_files=frozenset({"/i/api.h"}))
    assert (
        sem.function_noexcept(("", "_Z1fv"), file, False, artificial=artificial)
        is expected
    )


@pytest.mark.parametrize(("spelled", "expected"), [(False, None), (True, True)])
def test_a_destructor_without_a_specification_is_not_throwing(
    spelled: bool, expected: bool | None
) -> None:
    """[except.spec]/8 deduces it; only a spelled ``noexcept`` is a fact."""
    sem = CastxmlClangSemantics(noexcept=None, mention_files=frozenset())
    read = sem.function_noexcept(("_ZN1SD1Ev",), "/i/a.h", spelled, destructor=True)
    assert read is expected


def test_semantics_round_trip_through_the_root_attribute() -> None:
    sem = CastxmlClangSemantics(
        noexcept={"_Z1fv": True},
        mention_files=frozenset({"/i/api.h"}),
        concepts=[("template f(int)", "conj:", "/i/api.h")],
    )
    root = Element("CastXML")
    root.set(
        SEMANTICS_ATTR,
        json.dumps(
            {
                "noexcept": sem.noexcept,
                "mention_files": sorted(sem.mention_files),
                "concepts": [list(e) for e in sem.concepts or []],
            }
        ),
    )
    loaded = load_clang_semantics(root)
    assert (loaded.noexcept, loaded.mention_files, loaded.concepts) == (
        sem.noexcept,
        sem.mention_files,
        sem.concepts,
    )
    assert load_clang_semantics(Element("CastXML")).noexcept is None


@pytest.mark.parametrize(
    ("field", "invalid"),
    [
        ("callback_noexcept", {"_1:0": "throwing"}),
        ("callable_alias_suffixes", {"_1": " & const"}),
        ("nested_callable_alias_signatures", {"_1": ""}),
        ("deduced_returns", {"f": None}),
        ("literal_values", {"s": [256]}),
        ("literal_values", {"s": [True]}),
        ("deleted_declarations", {}),
        ("lambda_aliases", []),
        ("designator_orders", {"S": [1]}),
        ("enum_using_rows", {"": [["S", "E"]]}),
        ("pack_index_values", {"selected": 32}),
        ("class_template_arities", [["S", -1, "/i/api.h", True]]),
        ("class_template_arities", [["S", 0, "/i/api.h", 1]]),
        ("constexpr", {"f": 1}),
        ("record_call_traits", {"S": 1}),
        ("template_defaults", [["S", [True], "/i/api.h"]]),
        ("witnessed_base_members", {"ns::S": "[not an array]"}),
        ("friend_template_grants", {"S": "Grant"}),
        ("friend_template_grants", {"S": [""]}),
        ("variable_alignment", {"v": True}),
        ("noexcept", {"f": 1}),
        ("concepts", [["S", "conj:"]]),
    ],
)
def test_semantics_cache_rejects_a_corrupt_fact(field: str, invalid: object) -> None:
    sidecar = {
        "callback_noexcept": {"_1:0": False},
        "callable_alias_suffixes": {"_1": " & noexcept"},
        "nested_callable_alias_signatures": {"_1": "void (*)(int (*)(char))"},
        "deduced_returns": {"f": "int"},
        "literal_values": {"s": [0, 255], "i": 42, "r": "0x1p0"},
        "deleted_declarations": [],
        "lambda_aliases": {},
        "designator_orders": {"S": ["x", "y"]},
        "enum_using_rows": {"": [["", "E", "S"]]},
        "pack_index_values": {"selected": "32"},
        "class_template_arities": [["S", 0, "/i/api.h", True]],
        "constexpr": {"f": False},
        "record_call_traits": {"S": True},
        "template_defaults": [["S", ["int"], "/i/api.h"]],
        "witnessed_base_members": {"S": ["_ZN4Impl1fEv"]},
        "friend_template_grants": {"S": ["Grant"], "T": []},
        "variable_alignment": {"v": 8},
        "noexcept": {"f": False},
        "concepts": [["S", "conj:", "/i/api.h"]],
    }
    assert valid_semantics_sidecar(sidecar) is not None
    assert valid_semantics_sidecar({**sidecar, field: invalid}) is None


def test_a_c_parse_that_spells_no_joined_fact_runs_no_clang(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_process(*args: object, **kwargs: object) -> None:
        raise AssertionError("clang was run")

    monkeypatch.setattr("subprocess.Popen", no_process)
    header = tmp_path / "api.h"
    header.write_text("int f(void) __THROW;\n")
    root = Element("CastXML")
    SubElement(root, "File", id="f1", name=str(header))
    SubElement(root, "Function", id="_1", name="f", mangled="f", file="f1")
    out = join_clang_semantics(
        root, "k", headers=[header], extra_includes=[], compiler="cc",
        gcc_path=None, gcc_prefix=None, gcc_options=None, gcc_option_tokens=(),
        sysroot=None, nostdinc=False, lang="c", extra_hash_dirs=(),
    )  # fmt: skip
    # Known and empty: the header spells no attribute either.
    assert {
        kind for kind, facts in json.loads(out.get(SEMANTICS_ATTR, "")).items() if facts
    } == {"source_names"}


def _doc(producer: str, functions: list[dict]) -> dict:
    return {"ast_producer": producer, "functions": functions}


def test_pre_46_castxml_noexcept_false_loads_as_unknown() -> None:
    doc = _doc(
        "castxml",
        [
            {"mangled": "_ZNK5Shape4areaEv", "is_noexcept": False},
            {"mangled": "__abicheck_ctor__Shape()", "is_noexcept": False},
            {"mangled": "~Shape", "is_noexcept": False},
            {"mangled": "c_api", "is_noexcept": False},  # C: no specification
            {"mangled": "_Z1fv"},  # key absent: the stored default False
        ],
    )
    migrated, notices = migrate_castxml_noexcept(doc, 45)
    assert [f.get("is_noexcept", False) for f in migrated["functions"]] == [
        None,
        None,
        None,
        False,
        None,
    ]
    assert notices and "re-dump" in notices[0]
    assert doc["functions"][0]["is_noexcept"] is False  # not mutated in place


@pytest.mark.parametrize(
    ("producer", "generation"), [("clang", 45), ("hybrid", 45), ("castxml", 46)]
)
def test_migration_leaves_other_producers_and_new_generations(
    producer: str, generation: int
) -> None:
    doc = _doc(producer, [{"mangled": "_Z1fv", "is_noexcept": False}])
    assert migrate_castxml_noexcept(doc, generation) == (doc, [])


def test_an_unobserved_specification_survives_a_save_and_load(tmp_path: Path) -> None:
    """Live and stored operands agree: the not-observed state is carried by
    the ``abicheck.noexcept_unobserved`` extension fact, and an observed
    ``True``/``False`` by the stored value."""
    from abicheck.model import AbiSnapshot, FactStatus, Function
    from abicheck.serialization import load_snapshot
    from abicheck.storage.snapshot_codec import save_snapshot

    snap = AbiSnapshot(
        library="l",
        version="1",
        functions=[
            Function("f", "_Z1fv", "void", is_noexcept=None),
            Function("g", "_Z1gv", "void", is_noexcept=True),
            Function("h", "_Z1hv", "void"),
        ],
    )
    path = tmp_path / "s.json"
    save_snapshot(snap, path)
    loaded = {f.mangled: f for f in load_snapshot(path).declarations.functions}
    assert [
        (m, loaded[m].is_noexcept, loaded[m].is_noexcept_fact.status)  # type: ignore[union-attr]
        for m in ("_Z1fv", "_Z1gv", "_Z1hv")
    ] == [
        ("_Z1fv", False, FactStatus.NOT_COLLECTED),
        ("_Z1gv", True, FactStatus.PRESENT),
        ("_Z1hv", False, FactStatus.PRESENT),
    ]
    assert "is_noexcept_fact" not in path.read_text()


def test_mention_gate_reads_only_local_headers(tmp_path: Path) -> None:
    """The clang pass runs only for a header beside a given one that can spell
    an exception specification: a system header that spells ``noexcept``
    does not trigger it, a local one spelling it through a macro does."""
    from abicheck.extract.headers.castxml.clang_semantics_join import _mention_files

    inc = tmp_path / "include"
    inc.mkdir()
    api = inc / "api.h"
    api.write_text('#include "detail/cfg.h"\nint f() API_NOTHROW;\n')
    (inc / "detail").mkdir()
    cfg = inc / "detail" / "cfg.h"
    cfg.write_text("#define API_NOTHROW\n")
    plain = inc / "plain.h"
    plain.write_text("int g();\n")
    system = tmp_path / "sys" / "string.h"
    system.parent.mkdir()
    system.write_text("void s() noexcept;\n")
    root = Element("CastXML")
    for i, path in enumerate((api, cfg, plain, system)):
        SubElement(root, "File", id=f"f{i}", name=str(path))
    assert _mention_files(root, [api]) == frozenset({str(api), str(cfg)})
    assert _mention_files(root, [plain]) == frozenset({str(api), str(cfg)})
    assert _mention_files(root, [system]) == frozenset({str(system)})


def test_concept_entries_keep_public_declarations_and_overload_variants() -> None:
    """The castxml path filters the clang join's entries by its own public
    set. A private-header template is excluded, and public declarations with
    different constraints are preserved as a set of overload variants."""
    from abicheck.extract.declaration_provenance import build_public_set
    from abicheck.extract.headers.clang.concept_constraints import (
        public_concept_constraints,
    )

    segs, dirs, have = build_public_set(["/pkg/include/api.h"], [])
    assert have
    entries = [
        ("template f(int)", "conj:a", "/pkg/include/api.h"),
        ("template g(int)", "conj:b", "/pkg/src/private.h"),
        ("template h(int)", "conj:c", "/pkg/include/api.h"),
        ("template h(int)", "conj:d", "/pkg/include/api.h"),
        ("template k(int)", "conj:e", "/pkg/include/api.h"),
        ("template k(int)", "conj:e", "/pkg/include/api.h"),
    ]
    assert public_concept_constraints(entries, segs, dirs) == {
        "overload template h(int)": '["conj:c", "conj:d"]',
        "template f(int)": "conj:a",
        "template k(int)": "conj:e",
    }


def test_function_key_does_not_need_a_mangled_name() -> None:
    """Without (or with a foreign) mangled name, a function is still keyed by
    its qualified name, arity and const-ness; overloads that disagree drop."""
    from abicheck.extract.headers.castxml.clang_semantics_join import function_decl_key

    parm = {"kind": "ParmVarDecl", "name": "x"}
    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            {
                "kind": "NamespaceDecl",
                "name": "ns",
                "inner": [
                    _record(
                        "S",
                        _fn(
                            "CXXMethodDecl",
                            "area",
                            "int () const noexcept",
                            "?area@S@ns@@QEBAHXZ",
                        ),
                        _fn("CXXMethodDecl", "area", "int ()"),
                        _fn("CXXMethodDecl", "g", "void (int) noexcept", inner=[parm]),
                        _fn("CXXMethodDecl", "g", "void (double)", inner=[parm]),
                    ),
                    _fn("FunctionDecl", "count", "int (int)", inner=[parm]),
                ],
            }
        ],
    }
    got = clang_noexcept_map(root)
    assert got[function_decl_key("ns::S", "area", 0, True)] is True
    assert got[function_decl_key("ns::S", "area", 0, False)] is False
    assert got[function_decl_key("ns", "count", 1, False)] is False
    assert function_decl_key("ns::S", "g", 1, False) not in got  # overloads disagree
    assert function_decl_key("ns::S", "~S", 0, False) == ""


@pytest.mark.parametrize(
    ("layout", "argument", "needs_traits"),
    [
        ('incomplete="1"', False, False),
        ('size="192"', False, False),
        ('size="64"', False, True),
        ('size="192"', True, True),
    ],
)
def test_call_traits_join_only_when_the_slot_can_use_it(layout, argument, needs_traits):
    from defusedxml.ElementTree import fromstring

    from abicheck.extract.headers.castxml.return_by_value import (
        has_record_argument,
    )

    root = fromstring(
        f'<CastXML><Struct id="r" {layout}/><FundamentalType id="v" name="void"/>'
        f'<Function name="api" returns="{("v" if argument else "r")}">'
        + ('<Argument type="r"/>' if argument else "")
        + "</Function></CastXML>"
    )
    assert has_record_argument(root, is_dependency=lambda _path: False) is needs_traits


@pytest.mark.parametrize(
    ("function_file", "argument", "needs_traits"),
    [
        ("system", "record", False),
        ("owned", "record", True),
        ("owned", "callback", True),
        ("explicit", "record", True),
        ("unclassified", "record", True),
    ],
)
def test_record_call_trait_gate_uses_header_ownership(
    tmp_path, function_file, argument, needs_traits
):
    from abicheck.extract.dependency_header_roots import dependency_header_predicate
    from abicheck.extract.headers.castxml.return_by_value import has_record_argument

    include = tmp_path / "usr" / "include"
    public_dir = include / "mylib"
    root = Element("CastXML")
    for name, path in (
        ("system", include / "stdlib.h"),
        ("owned", public_dir / "detail.h"),
        ("explicit", include / "api.h"),
    ):
        SubElement(root, "File", id=name, name=str(path))
    SubElement(root, "Struct", id="record", file="system", size="64")
    SubElement(root, "FundamentalType", id="int", name="int")
    callback = SubElement(root, "FunctionType", id="signature", returns="int")
    SubElement(callback, "Argument", type="record")
    SubElement(root, "PointerType", id="callback", type="signature")
    fn = SubElement(root, "Function", name="api", file=function_file, returns="int")
    SubElement(fn, "Argument", type=argument)
    is_dependency = dependency_header_predicate(
        [public_dir / "api.h", include / "api.h"]
    )
    assert is_dependency(str(include / "stdlib.h"))
    assert has_record_argument(root, is_dependency=is_dependency) is needs_traits


def test_castxml_callable_alias_join_requires_one_scoped_target() -> None:
    root = Element("CastXML")
    SubElement(root, "Namespace", id="_global", name="::")
    SubElement(root, "Namespace", id="_anonymous", context="_global")
    SubElement(root, "Function", id="_local", context="_global")
    SubElement(root, "FunctionType", id="_function")
    SubElement(root, "PointerType", id="_pointer", type="_function")
    for name, id_, context, target in (
        ("Plain", "_plain", "_global", "_pointer"),
        ("DuplicateXML", "_duplicate1", "_global", "_pointer"),
        ("DuplicateXML", "_duplicate2", "_global", "_pointer"),
        ("DuplicateClang", "_ambiguous", "_global", "_pointer"),
        ("Hidden", "_hidden", "_anonymous", "_pointer"),
        ("Local", "_nested", "_local", "_pointer"),
        ("Derived", "_derived", "_global", "_plain"),
    ):
        SubElement(
            root, "Typedef", id=id_, name=name, context=context, type=target, file="api"
        )

    def declaration(name: str, spelling: str, **proto_fields) -> dict:
        proto = {
            "kind": "FunctionProtoType",
            "cc": "cdecl",
            "type": {"qualType": spelling},
        }
        proto.update(proto_fields)
        return {
            "kind": "TypeAliasDecl",
            "name": name,
            "inner": [{"kind": "PointerType", "inner": [proto]}],
        }

    candidates = callable_alias_candidates(root, {"api"})
    assert candidates == {
        ("Plain",): ("_plain", "PointerType"),
        ("DuplicateClang",): ("_ambiguous", "PointerType"),
        ("Derived",): ("_derived", "PointerType"),
    }
    proto = declaration("Plain", "int (int)")
    clang = {
        "inner": [
            {
                "kind": "LinkageSpecDecl",
                "inner": [
                    proto,
                    declaration("Hidden", "int (int)"),
                    declaration("DuplicateClang", "int (int)"),
                    declaration(
                        "DuplicateClang", "int (int) noexcept", exceptionSpec="noexcept"
                    ),
                ],
            }
        ]
    }
    assert resolve_callable_alias_evidence(clang, candidates)[
        "callable_alias_suffixes"
    ] == {"_plain": ""}
    proto["inner"][0]["inner"][0].update(
        exceptionSpec="noexcept", type={"qualType": "int (int) noexcept"}
    )
    assert resolve_callable_alias_evidence(clang, candidates)[
        "callable_alias_suffixes"
    ] == {"_plain": " noexcept"}
    proto["inner"][0]["inner"][0]["type"]["qualType"] = (
        "int (int) noexcept(sizeof(int) > 0)"
    )
    assert (
        resolve_callable_alias_evidence(clang, candidates)["callable_alias_suffixes"]
        == {}
    )
    assert decode_callable_alias_suffixes({"_plain": None}) is None
    assert decode_callable_alias_suffixes({"_plain": ""}) == {"_plain": ""}


def test_ctor_scope_uses_only_reconstructible_specializations() -> None:
    def specialization(arg: dict, symbol: str, **extra: object) -> dict:
        return {
            "kind": "ClassTemplateSpecializationDecl",
            "name": "Box",
            "inner": [
                {"kind": "TemplateArgument", **arg},
                _fn("CXXConstructorDecl", "Box", "void () noexcept", symbol),
            ],
            **extra,
        }

    root = {
        "inner": [
            {
                "kind": "ClassTemplateDecl",
                "name": "Box",
                "inner": [
                    _record("Box", _fn("CXXConstructorDecl", "Box", "void ()")),
                    specialization({"type": {"qualType": "int"}}, "local"),
                ],
            },
            specialization({"value": 1}, "unresolved"),
            specialization(
                {"type": {"qualType": "long"}}, "foreign", parentDeclContextId="ns"
            ),
        ]
    }
    assert clang_noexcept_map(root) == {
        "ctor:Box#0": False,
        "ctor:Box<int>#0": True,
        "local": True,
        "unresolved": True,
        "foreign": True,
    }
