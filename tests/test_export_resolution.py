# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Export resolution: how much of an export table the public contract places.

Three things the public-template amendment left open:

1. The vtable / typeinfo / typeinfo-name / VTT / thunk exports of an admitted
   template instantiation stayed outside the contract, and the instantiation's
   member functions still drew ``exported_not_public``: the contract and the
   export accounting disagreed.
2. Nothing reported the exports the contract could not place (a template
   whose header the run does not parse): their findings read UNKNOWN with no
   aggregate saying why. ``export_resolution`` groups them by owning
   template / class / namespace, with a hint, in ``compare`` and ``dump``.
3. A growing unresolved share had no signal; ``unresolved_export_ratio_increased``
   is the informational one (COMPATIBLE: no exit-code change).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.buildsource.export_resolution import unresolved_owner
from abicheck.model import RecordType
from abicheck.model.vocabulary import ScopeOrigin
from abicheck.policy.public_template_instantiations import artifact_subject
from tests._abicheck_subprocess import abicheck_command, abicheck_env

# -- Unit: the subject a class artifact is judged by -------------------------


@pytest.mark.parametrize(
    ("symbol", "subject"),
    [
        ("_ZTV3BoxI1WE", "_Z3BoxI1WE"),  # vtable
        ("_ZTI3BoxI1WE", "_Z3BoxI1WE"),  # typeinfo
        ("_ZTS3BoxI1WE", "_Z3BoxI1WE"),  # typeinfo name
        ("_ZTT3BoxI1WE", "_Z3BoxI1WE"),  # VTT
        ("_ZThn8_N3BoxI1WE1fEv", "_ZN3BoxI1WE1fEv"),  # non-virtual thunk
        ("_ZTv0_n24_N3BoxI1WE1fEv", "_ZN3BoxI1WE1fEv"),  # virtual thunk
        ("_ZTCN1A1BE0_N1A1CE", None),  # construction vtable: no single owner
        ("_ZN3BoxI1WE1fEv", "_ZN3BoxI1WE1fEv"),  # not an artifact: itself
        ("_ZThn8_", None),  # malformed thunk: no claim
    ],
)
def test_artifact_subject(symbol: str, subject: str | None) -> None:
    assert artifact_subject(symbol) == subject


# -- Unit: the owner an unresolved export is grouped under -------------------


@pytest.mark.parametrize(
    ("symbol", "internal"),
    [
        ("_ZN3BoxIN6detail1HEE1fEv", True),  # argument in `detail`
        ("_ZTV3BoxIN6detail1HEE", True),  # ... its vtable too
        ("_ZN3BoxISt6vectorIN2ns4impl1XESaIS3_EEE1fEv", True),  # nested `impl`
        ("_ZN3BoxI1WE1fEv", False),  # a public argument
        ("_ZN3BoxIiE1fEv", False),  # a builtin argument
        ("_ZN6detail3runEv", False),  # owner scope is not an argument
        ("_ZN3BoxI6detailE1fEv", False),  # a type *named* detail is no namespace
    ],
)
def test_internal_template_argument(symbol: str, internal: bool) -> None:
    from abicheck.buildsource.export_resolution import has_internal_template_argument

    assert has_internal_template_argument(symbol) is internal


@pytest.mark.parametrize(
    ("symbol", "owner"),
    [
        # a member of a template instantiation: the template
        ("_ZN2ns3BoxI1WE1fEv", ("ns::Box", "template")),
        # the template's own artifacts and structors: the template too
        ("_ZTVN2ns3BoxI1WEE", ("ns::Box", "template")),
        ("_ZN2ns3BoxI1WEC1Ev", ("ns::Box", "template")),
        # a non-template class's vtable: the class, not its namespace
        ("_ZTVN2ns5ErrorE", ("ns::Error", "class")),
        ("_ZN2ns5ErrorC1Ev", ("ns::Error", "class")),
        ("_ZN2ns5ErrorD0Ev", ("ns::Error", "class")),
        # a thunk names a method: its class owns it
        ("_ZThn8_N2ns5ErrorD1Ev", ("ns::Error", "class")),
        ("_ZTv0_n24_N2ns5Error4whatEv", ("ns::Error", "class")),
        # a plain function: its namespace
        ("_ZN2ns2v13runEv", ("ns::v1", "namespace")),
        # unscoped C++ and C symbols, and an unparsable one: global
        ("_Z3foov", ("<global>", "namespace")),
        ("plain_c", ("<global>", "namespace")),
    ],
)
def test_unresolved_owner(symbol: str, owner: tuple[str, str]) -> None:
    assert unresolved_owner(symbol) == owner


# -- Integration -------------------------------------------------------------

_UMBRELLA = '#pragma once\n#include "api/box.hpp"\n'
_BOX = (
    "#pragma once\n"
    "struct W { int a; };\n"
    "namespace detail { struct H { int a; }; }\n"
    "template <class T> struct Box { virtual ~Box(); virtual int f(); T t; };\n"
)
# Declared in the include tree, but the umbrella does not reach it.
_HIDDEN = (
    "#pragma once\n"
    '#include "api/box.hpp"\n'
    "template <class T> struct Hid { virtual ~Hid(); virtual int g(); T t; };\n"
)
_SOURCE = (
    '#include "api/box.hpp"\n'
    '#include "api/hidden.hpp"\n'
    "template <class T> Box<T>::~Box() {}\n"
    "template <class T> int Box<T>::f() { return 1; }\n"
    "template <class T> Hid<T>::~Hid() {}\n"
    "template <class T> int Hid<T>::g() { return 2; }\n"
    "template struct Box<W>;\n"
    "template struct Box<detail::H>;\n"
)


def _require(*tools: str) -> None:
    for tool in tools:
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} not installed")


def _run(*args: object) -> subprocess.CompletedProcess[str]:
    run = subprocess.run(
        abicheck_command(*args),
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    assert run.returncode in (0, 1, 2, 4), run.stderr
    return run


def _dump(tmp: Path, tag: str, frontend: str, extra: str) -> tuple[Path, str]:
    d = tmp / tag
    (d / "include" / "api").mkdir(parents=True)
    (d / "include" / "umbrella.hpp").write_text(_UMBRELLA, encoding="utf-8")
    (d / "include" / "api" / "box.hpp").write_text(_BOX, encoding="utf-8")
    (d / "include" / "api" / "hidden.hpp").write_text(_HIDDEN, encoding="utf-8")
    src = d / "api.cpp"
    src.write_text(_SOURCE + extra, encoding="utf-8")
    lib = d / "lib.so"
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-I", str(d / "include"), str(src), "-o", str(lib)],
        check=True,
    )
    cfg = tmp / "cfg.yml"
    cfg.write_text(f"compile:\n  frontend: {frontend}\n  lang: c++\n", "utf-8")
    snap = d / "s.json"
    run = _run(
        "dump",
        lib,
        "-H",
        d / "include" / "umbrella.hpp",
        "-I",
        d / "include",
        "--config",
        cfg,
        "-o",
        snap,
    )
    return snap, run.stderr


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_export_resolution_end_to_end(tmp_path: Path, frontend: str) -> None:
    _require("g++", frontend)
    old, _ = _dump(tmp_path, "v1", frontend, "")
    new, dump_err = _dump(tmp_path, "v2", frontend, "template struct Hid<W>;\n")

    from abicheck.buildsource.export_resolution import contract_export_resolution
    from abicheck.policy.public_surface_closure import resolve_public_surface
    from abicheck.serialization import load_snapshot

    snap = load_snapshot(old)
    public = resolve_public_surface(snap).public_symbols
    # 1. the admitted instantiation's class artifacts are in contract ...
    assert {"_ZTV3BoxI1WE", "_ZTI3BoxI1WE", "_ZTS3BoxI1WE"} <= public
    # ... and one over an internal argument is not
    assert "_ZTV3BoxIN6detail1HEE" not in public
    old_res = contract_export_resolution(snap)
    assert old_res is not None
    assert old_res.unresolved == 0
    assert old_res.internal > 0  # Box<detail::H> is accounted internal

    out, md = tmp_path / "r.json", tmp_path / "r.md"
    _run("compare", old, new, "-o", f"json={out}", "-o", f"markdown={md}")
    report = json.loads(out.read_text(encoding="utf-8"))
    kinds = {c["kind"] for c in report["changes"]}
    # the contract and the accounting agree: no exported_not_public on Box<W>
    assert not any(
        c["kind"] == "exported_not_public" and "3BoxI1W" in (c.get("symbol") or "")
        for c in report["changes"]
    )
    # 3. the share of unplaced exports grew: the informational signal fires
    assert "unresolved_export_ratio_increased" in kinds
    assert report["verdict"] != "BREAKING"

    # 2. the unreached template is reported as one group with its hint
    new_side = report["export_resolution"]["new"]
    assert report["export_resolution"]["old"]["unresolved"] == 0
    groups = {g["owner"]: g for g in new_side["unresolved_groups"]}
    assert set(groups) == {"Hid"}
    assert groups["Hid"]["owner_kind"] == "template"
    assert groups["Hid"]["count"] == new_side["unresolved"] > 0
    assert "not declared in the parsed public headers" in groups["Hid"]["hint"]
    assert "## Export resolution" in md.read_text(encoding="utf-8")
    assert "template Hid" in dump_err


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_class_artifact_hints_distinguish_parsed_and_unparsed_owners(
    tmp_path: Path, frontend: str
) -> None:
    _require("g++", frontend)
    public = tmp_path / "public.hpp"
    private = tmp_path / "private.hpp"
    for header, name in ((public, "Known"), (private, "Other")):
        header.write_text(
            f"namespace api {{ struct {name} {{ virtual ~{name}(); }}; }}"
        )
    source = tmp_path / "lib.cpp"
    source.write_text(
        '#include "public.hpp"\n#include "private.hpp"\n'
        "api::Known::~Known() {}\napi::Other::~Other() {}\n"
    )
    lib = tmp_path / "lib.so"
    subprocess.run(["g++", "-shared", "-fPIC", str(source), "-o", str(lib)], check=True)
    snapshot = tmp_path / "snapshot.json"
    _run(
        "dump",
        lib,
        "-H",
        public,
        "--set",
        f"compile.frontend={frontend}",
        "-o",
        snapshot,
    )
    report = tmp_path / "report.json"
    markdown = tmp_path / "report.md"
    _run(
        "compare",
        snapshot,
        snapshot,
        "-o",
        f"json={report}",
        "-o",
        f"markdown={markdown}",
    )
    parsed = json.loads(report.read_text())
    assert parsed["verdict"] == "NO_CHANGE"
    groups = {
        g["owner"]: g for g in parsed["export_resolution"]["new"]["unresolved_groups"]
    }
    for owner, expected in (("Known", "is declared"), ("Other", "has no confirmed")):
        hint = groups[f"api::{owner}"]["hint"]
        assert expected in hint
        assert hint in markdown.read_text()

    # The ELF emits metadata for both classes. Only the class in the
    # selected header can account for its vtable, RTTI and typeinfo name.
    exported = subprocess.check_output(
        ["nm", "-D", "--defined-only", str(lib)], text=True
    )
    metadata = [
        name for name in ("_ZTV", "_ZTI", "_ZTS") if f"{name}N3api5KnownE" in exported
    ]
    assert metadata == ["_ZTV", "_ZTI", "_ZTS"]
    assert groups["api::Other"]["count"] - groups["api::Known"]["count"] >= len(
        metadata
    )


# -- Unit: classification, grouping, hints and rendering ----------------------


def _resolve(
    monkeypatch, exports, categories, public, declared=frozenset(), records=()
):
    """``export_resolution`` over a stand-in snapshot whose export table is
    *exports* and whose accounting answers *categories* (default: an
    undeclared export) -- the leaves this module reads, nothing else."""
    import types

    import abicheck.buildsource.export_resolution as er

    monkeypatch.setattr(er, "default_export_names", lambda snap: exports)
    monkeypatch.setattr(er, "accounting_context", lambda *a: None)
    monkeypatch.setattr(
        er,
        "account_export",
        lambda sym, ctx: types.SimpleNamespace(
            category=categories.get(sym, "undeclared_export")
        ),
    )
    snap = types.SimpleNamespace(
        from_headers=True, declarations=types.SimpleNamespace(types=records)
    )
    return er.export_resolution(snap, frozenset(public), {}, frozenset(declared))


def test_classes_partition_the_export_table(monkeypatch) -> None:
    exports = [
        "_Z3apiv",  # in contract
        "_ZN6detail3runEv",  # internal scope
        "_ZN3BoxIN6detail1HEE1fEv",  # internal argument
        "_ZN3fmt6formatEv",  # leaked dependency (by accounting)
        "_ZN3HidI1WE1gEv",  # unresolved, template
        "_ZN3HidI1WED1Ev",  # unresolved, same template
        "_ZTVN2ns5ErrorE",  # unresolved, class
        "_ZN2ns3runEv",  # unresolved, namespace
    ]
    r = _resolve(
        monkeypatch,
        exports,
        {
            "_ZN3fmt6formatEv": "external_dependency",
            "_ZTVN2ns5ErrorE": "cxx_abi_artifact",
        },
        public={"_Z3apiv"},
    )
    assert (r.total, r.in_contract, r.internal, r.unresolved) == (8, 1, 3, 4)
    assert r.in_contract + r.internal + r.unresolved == r.total
    assert r.unresolved_ratio == 0.5
    groups = [(g.owner, g.owner_kind, g.count) for g in r.unresolved_groups]
    # largest group first, then by owner name
    assert groups == [
        ("Hid", "template", 2),
        ("ns", "namespace", 1),
        ("ns::Error", "class", 1),
    ]
    by_owner = {g.owner: g for g in r.unresolved_groups}
    assert by_owner["ns::Error"].reasons == {"cxx_abi_artifact": 1}
    assert by_owner["Hid"].examples == ("_ZN3HidI1WE1gEv", "_ZN3HidI1WED1Ev")
    d = r.to_dict()
    assert (
        d["unresolved"] == 4 and d["unresolved_groups"][0]["owner_kind"] == "template"
    )


def test_examples_are_capped(monkeypatch) -> None:
    exports = [f"_ZN3HidI1WE{len(n)}{n}Ev" for n in ("a", "bb", "ccc", "dddd", "eeeee")]
    r = _resolve(monkeypatch, exports, {}, public=set())
    (group,) = r.unresolved_groups
    assert group.count == 5 and len(group.examples) == 3


@pytest.mark.parametrize(
    ("symbol", "declared", "phrase"),
    [
        ("_ZN3HidI1WE1gEv", set(), "template `Hid` is not declared"),
        ("_ZN3HidI1WE1gEv", {"Hid"}, "template `Hid` is public, but"),
        ("_ZTVN2ns5ErrorE", set(), "class `ns::Error` has no confirmed"),
        ("_ZN2ns3runEv", set(), "exports of namespace `ns`"),
        ("_Z3foov", set(), "no parsed public header declares these"),
    ],
)
def test_hint_names_what_would_resolve_the_group(
    monkeypatch, symbol: str, declared: set[str], phrase: str
) -> None:
    r = _resolve(monkeypatch, [symbol], {}, public=set(), declared=declared)
    assert phrase in r.unresolved_groups[0].hint


@pytest.mark.parametrize("origin", [ScopeOrigin.PUBLIC_HEADER, ScopeOrigin.UNKNOWN])
def test_class_artifact_hint_uses_header_provenance(monkeypatch, origin) -> None:
    record = RecordType("Error", "struct", qualified_name="ns::Error", origin=origin)
    resolution = _resolve(
        monkeypatch,
        ["_ZTVN2ns5ErrorE", "_ZN2ns5ErrorC1Ev", "_ZN2ns5ErrorD0Ev"],
        {},
        public=set(),
        records=(record,),
    )
    (group,) = resolution.unresolved_groups
    assert group.owner == "ns::Error"
    assert group.count == resolution.unresolved == 3
    if origin is ScopeOrigin.PUBLIC_HEADER:
        assert "is declared" in group.hint
        assert "symbols were not matched" in group.hint
    else:
        assert "has no confirmed" in group.hint


def test_no_resolution_without_header_provenance_or_exports(monkeypatch) -> None:
    import types

    import abicheck.buildsource.export_resolution as er

    no_headers = types.SimpleNamespace(from_headers=False)
    assert er.export_resolution(no_headers, frozenset()) is None
    assert er.contract_export_resolution(no_headers) is None
    monkeypatch.setattr(er, "default_export_names", lambda snap: None)
    headers = types.SimpleNamespace(from_headers=True)
    assert er.export_resolution(headers, frozenset()) is None
    assert er.contract_export_resolution(headers) is None


def test_markdown_section(monkeypatch) -> None:
    from abicheck.report.export_resolution_markdown import (
        MAX_GROUPS,
        render_export_resolution_section,
    )

    exports = [f"_ZN{len(n)}{n}1fEv" for n in (f"ns{i}" for i in range(MAX_GROUPS + 2))]
    side = _resolve(monkeypatch, exports, {}, public=set()).to_dict()
    clean = {**side, "unresolved": 0, "unresolved_groups": []}
    lines = render_export_resolution_section({"old": clean, "new": side})
    text = "\n".join(lines)
    assert lines[0] == "## Export resolution"
    assert "old: 12 exports — 0 in contract, 0 internal, 0 unresolved (0.0%)" in text
    assert "new: 12 exports — 0 in contract, 0 internal, 12 unresolved (100.0%)" in text
    assert "… 2 more groups (2 exports)" in text
    # nothing to say: no section
    assert render_export_resolution_section({"old": clean, "new": clean}) == []
    assert render_export_resolution_section(None) == []
    assert render_export_resolution_section({"old": None, "new": None}) == []


@pytest.mark.parametrize(
    ("old", "new", "fires"),
    [
        (0.10, 0.20, True),  # rose by ten points
        (0.10, 0.105, False),  # within the one-point epsilon
        (0.20, 0.10, False),  # fell
        (None, 0.50, False),  # no contract on the old side: no claim
        (0.10, None, False),  # ... nor on the new side
    ],
)
def test_unresolved_ratio_signal(monkeypatch, old, new, fires: bool) -> None:
    import types

    import abicheck.diff_surface_metrics as dsm

    o, n = types.SimpleNamespace(), types.SimpleNamespace()
    monkeypatch.setattr(
        dsm, "unresolved_export_ratio", lambda snap, s=None: old if snap is o else new
    )
    changes = dsm._unresolved_export_ratio_drift(o, n, None)
    assert [c.kind.value for c in changes] == (
        ["unresolved_export_ratio_increased"] if fires else []
    )
    if fires:
        assert (changes[0].old_value, changes[0].new_value) == (
            f"{old:.4f}",
            f"{new:.4f}",
        )
