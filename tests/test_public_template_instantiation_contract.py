"""ADR-049's 2026-12 amendment: an exported instantiation of a public template
over public arguments is in the ``public`` contract; any other instantiation
stays unresolved, never proven out.

The unit half checks the admission rule over an exhaustive small domain of
(template visibility x argument kind x entity shape), each expected answer
written by hand from the rule. The integration half runs the public CLI on
catalog case180 (live binaries and stored snapshots, both header backends)
plus a private-argument sibling that must not be admitted.
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.model import AbiSnapshot
from abicheck.policy.public_surface_index import PublicSurface
from abicheck.policy.public_template_instantiations import (
    admit_public_template_instantiations,
    public_template_instantiation,
    public_template_names,
)
from tests._abicheck_subprocess import abicheck_command, abicheck_env

_ROOT = Path(__file__).resolve().parents[1]

# -- Unit: the admission rule --------------------------------------------------

_PUBLIC_TYPES = frozenset({"api::Widget", "Widget"})
_TEMPLATES = frozenset({("api", "Box"), ("api", "detail", "Pool")})

# Template-argument encodings, each with whether it is public.
_ARGS = {
    "builtin": ("i", True),
    "public_type": ("NS_6WidgetE", True),
    "private_type": ("NS_6HiddenE", False),
    "internal_ns_type": ("NS_6detail6WidgetE", False),
    "std_abbreviation": ("Ss", True),
    # the bare leaf of a public type names a different, private type here
    "other_scope_same_leaf": ("N5other6WidgetE", False),
    # a non-type argument is judged by its type
    "public_enum_literal": ("LNS_6WidgetE7E", True),
    "private_enum_literal": ("LNS_6HiddenE7E", False),
}
# Entity shapes over the api::Box<ARG> instantiation, all mangled from
# ``namespace api { template <class T> struct Box { ... }; }``.
_SHAPES = {
    "member_function": "_ZN3api3BoxI{a}E3getEv",
    "function_local_static": "_ZZN3api3BoxI{a}E8instanceEvE5value",
    "static_member": "_ZN3api3BoxI{a}E5countE",
}


@pytest.mark.parametrize(("arg", "shape"), list(itertools.product(_ARGS, _SHAPES)))
def test_public_template_admitted_iff_arguments_are_public(
    arg: str, shape: str
) -> None:
    encoding, public = _ARGS[arg]
    symbol = _SHAPES[shape].format(a=encoding)
    got = public_template_instantiation(symbol, _TEMPLATES, _PUBLIC_TYPES)
    assert got == ("api::Box" if public else None), symbol


@pytest.mark.parametrize(
    "symbol",
    [
        # A template no public header declares.
        "_ZN3api5OtherIiE3getEv",
        # A public template in an internal namespace (rule 2: unresolved).
        "_ZN3api6detail4PoolIiE3getEv",
        # A free operator template: the marker is not matched, so it stays
        # unresolved rather than being judged by its enclosing namespace.
        "_ZN3apiplINS_6WidgetEEEvT_",
        # Not an instantiation at all.
        "_ZN3api6Widget3getEv",
        "get_widget_id",
    ],
)
def test_other_exports_are_not_admitted(symbol: str) -> None:
    assert public_template_instantiation(symbol, _TEMPLATES, _PUBLIC_TYPES) is None


def test_template_names_come_from_the_stored_table() -> None:
    snap = AbiSnapshot(
        library="l",
        version="1",
        cxx_template_defaults={
            "class api::Box": (None,),
            # a function template's key spells its signature; only the name counts
            "function api::twice(type-param-0 (type-param-0, int))": (None,),
            # ... except operator(), whose own parentheses are part of the name
            "function api::X::operator()(type-param-0 (int))": (None,),
            "not-a-family key": (None,),
        },
    )
    assert public_template_names(snap) == {
        ("api", "Box"),
        ("api", "twice"),
        ("api", "X", "operator()"),
    }


_BOX_WIDGET = "_ZN3api3BoxINS_6WidgetEE3getEv"
_BOX_HIDDEN = "_ZN3api3BoxINS_6HiddenEE3getEv"


@pytest.mark.parametrize(
    ("resolvable", "table", "admitted"),
    [
        (True, {"class api::Box": (None,)}, {_BOX_WIDGET}),
        # no header provenance: the surface is not touched
        (False, {"class api::Box": (None,)}, set()),
        # no public template at all
        (True, {}, set()),
    ],
)
def test_admission_adds_only_public_instantiations(
    resolvable: bool, table: dict, admitted: set[str]
) -> None:
    snap = AbiSnapshot(library="l", version="1", cxx_template_defaults=table)
    surface = PublicSurface(
        public_symbols={"api_init"},
        public_types={"api::Widget"},
        resolvable=resolvable,
        undeclared_export_symbols={_BOX_WIDGET, _BOX_HIDDEN},
    )
    got = admit_public_template_instantiations(snap, surface)
    assert got is surface
    assert got.public_symbols == {"api_init"} | admitted


# -- Integration: the public CLI on case180 and a private sibling -------------

_LINUX_ONLY = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="GNU_UNIQUE is an ELF/GCC feature"
)

_CASE180 = _ROOT / "catalog" / "cases" / "case180_symbol_binding_lost_unique"

_PRIVATE_ARG_HEADER = """#pragma once
template <typename T>
struct Registry {
    static T& instance() {
        static T value{};
        return value;
    }
};
extern "C" int get_widget_id();
"""
_PRIVATE_ARG_SOURCE = """#include "v.hpp"
namespace { struct Hidden { int id = 7; }; }
extern "C" int get_widget_id() { return Registry<Hidden>::instance().id; }
"""


def _require(*tools: str) -> None:
    for tool in tools:
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} not installed")


def _run(*args: object, check: bool = True) -> subprocess.CompletedProcess[str]:
    run = subprocess.run(
        abicheck_command(*args),
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    if check:
        assert run.returncode in (0, 1, 2, 4), run.stderr
    return run


def _build_pair(tmp: Path, sources: dict[str, tuple[Path, Path]]) -> list[Path]:
    libs = []
    for tag, extra in (("v1", []), ("v2", ["-fno-gnu-unique"])):
        src, hdr = sources[tag]
        lib = tmp / f"lib{tag}.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-g",
                *extra,
                "-shared",
                "-fPIC",
                f"-I{hdr.parent}",
                str(src),
                "-o",
                str(lib),
            ],
            check=True,
        )
        libs.append(lib)
    return libs


def _report(tmp: Path, old: Path, new: Path, *extra: object) -> dict:
    out = tmp / f"report-{old.stem}-{new.stem}.json"
    _run("compare", old, new, "--contract", "public", *extra, "-o", f"json={out}")
    return json.loads(out.read_text(encoding="utf-8"))


def _cfg(tmp: Path, frontend: str) -> Path:
    cfg = tmp / f"{frontend}.yml"
    cfg.write_text(f"compile:\n  frontend: {frontend}\n  lang: c++\n", "utf-8")
    return cfg


def _compare_live_and_stored(
    tmp: Path, libs: list[Path], headers: tuple[Path, Path], frontend: str
) -> list[dict]:
    cfg = _cfg(tmp, frontend)
    snaps = []
    for lib, hdr in zip(libs, headers, strict=True):
        snap = tmp / f"{lib.stem}-{frontend}.json"
        _run("dump", lib, "-H", hdr, "--config", cfg, "-o", snap)
        snaps.append(snap)
    live = _report(
        tmp,
        *libs,
        "--header",
        f"old={headers[0]}",
        "--header",
        f"new={headers[1]}",
        "--config",
        cfg,
    )
    stored = _report(tmp, *snaps)
    return [live, stored]


@pytest.mark.integration
@_LINUX_ONLY
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_case180_binding_loss_is_in_the_public_contract(
    tmp_path: Path, frontend: str
) -> None:
    _require("g++", "castxml" if frontend == "castxml" else "clang")
    headers = (_CASE180 / "v1.hpp", _CASE180 / "v2.hpp")
    libs = _build_pair(
        tmp_path,
        {
            "v1": (_CASE180 / "v1.cpp", headers[0]),
            "v2": (_CASE180 / "v2.cpp", headers[1]),
        },
    )
    for report in _compare_live_and_stored(tmp_path, libs, headers, frontend):
        kinds = {c["kind"] for c in report["changes"]}
        assert "symbol_binding_lost_unique" in kinds
        assert report["verdict"] == "COMPATIBLE_WITH_RISK"


@pytest.mark.integration
@_LINUX_ONLY
def test_private_argument_instantiation_is_not_admitted(tmp_path: Path) -> None:
    _require("g++", "castxml")
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    hdr = src_dir / "v.hpp"
    hdr.write_text(_PRIVATE_ARG_HEADER, encoding="utf-8")
    src = src_dir / "v.cpp"
    src.write_text(_PRIVATE_ARG_SOURCE, encoding="utf-8")
    libs = _build_pair(tmp_path, {"v1": (src, hdr), "v2": (src, hdr)})
    for report in _compare_live_and_stored(tmp_path, libs, (hdr, hdr), "castxml"):
        binding = [
            c for c in report["changes"] if c["kind"] == "symbol_binding_lost_unique"
        ]
        assert binding == []
        assert report["verdict"] == "NO_CHANGE"


def test_operator_markers_are_judged_only_through_a_class_template() -> None:
    # even with the namespace itself in the table, a free operator template
    # is never admitted by its enclosing scope
    templates = _TEMPLATES | {("api",)}
    assert (
        public_template_instantiation("_ZN3apiplIiEEvT_", templates, _PUBLIC_TYPES)
        is None
    )
    # a member operator of a public class-template specialization is judged by Box
    assert (
        public_template_instantiation(
            "_ZN3api3BoxIiEplERKS1_", _TEMPLATES, _PUBLIC_TYPES
        )
        == "api::Box"
    )


def test_a_bare_leaf_of_a_namespaced_public_type_proves_no_global_type() -> None:
    from abicheck.policy.public_template_instantiations import _qualified_public_types

    # the closure records other::Widget and its bare RecordType.name
    got = _qualified_public_types({"other::Widget", "Widget", "Global"})
    assert got == frozenset({"other::Widget", "Global"})
    # so a global ::Widget argument is not admitted on other::Widget's leaf
    assert (
        public_template_instantiation("_ZN3api3BoxI6WidgetE3getEv", _TEMPLATES, got)
        is None
    )
    assert (
        public_template_instantiation("_ZN3api3BoxI6GlobalE3getEv", _TEMPLATES, got)
        == "api::Box"
    )


@pytest.mark.parametrize(
    ("names", "global_records", "admitted"),
    [
        # a proven global Widget next to a public other::Widget is admitted
        ({"other::Widget", "Widget"}, {"Widget"}, True),
        # without that proof the bare leaf stays unproven
        ({"other::Widget", "Widget"}, set(), False),
        # a global record that is not public proves nothing
        ({"other::Widget"}, {"Widget"}, False),
        # a lone global Widget needs no proof
        ({"Widget"}, set(), True),
    ],
)
def test_a_proven_global_record_keeps_its_bare_name(
    names: set[str], global_records: set[str], admitted: bool
) -> None:
    from abicheck.policy.public_template_instantiations import _qualified_public_types

    public = _qualified_public_types(names, frozenset(global_records))
    got = public_template_instantiation(
        "_ZN3api3BoxI6WidgetE3getEv", _TEMPLATES, public
    )
    assert (got == "api::Box") is admitted


@pytest.mark.parametrize(
    ("qualified", "origin", "is_global"),
    [
        (None, "public_header", True),
        ("other::Widget", "public_header", False),
        (None, "private_header", False),
    ],
)
def test_global_records_come_from_public_header_records(
    qualified: str | None, origin: str, is_global: bool
) -> None:
    from types import SimpleNamespace

    from abicheck.model.vocabulary import ScopeOrigin
    from abicheck.policy.public_template_instantiations import _global_records

    rec = SimpleNamespace(
        name="Widget", qualified_name=qualified, origin=ScopeOrigin(origin)
    )
    snap = SimpleNamespace(declarations=SimpleNamespace(types=[rec]))
    assert ("Widget" in _global_records(snap)) is is_global  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("symbol", "admitted"),
    [
        # a private argument of a later templated component is checked
        ("_ZN3api3BoxIiE7convertINS_6HiddenEEEvT_", False),
        ("_ZN3api3BoxIiE7convertINS_6WidgetEEEvT_", True),
        # arguments are read from the entity, never from its return type
        ("_ZN3api3BoxINS_6HiddenEE7convertIiEENS0_INS_6WidgetEEET_", False),
        ("_ZN3api3BoxINS_6WidgetEE7convertIiEENS0_INS_6HiddenEEET_", True),
        # a member operator template carries its own arguments: unadmitted
        ("_ZN3api3BoxIiEplIiEEvT_", False),
    ],
)
def test_every_argument_list_of_the_entity_is_judged(
    symbol: str, admitted: bool
) -> None:
    got = public_template_instantiation(symbol, _TEMPLATES, _PUBLIC_TYPES)
    assert (got == "api::Box") is admitted
