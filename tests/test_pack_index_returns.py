"""Compiler, comparison and snapshot tests for pack-indexed C export returns."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from xml.etree.ElementTree import Element

import pytest

from abicheck.extract.headers.castxml.context import CastxmlParserContext
from abicheck.extract.headers.castxml.pack_index_parameters import (
    pack_index_parameter_type,
    pack_index_return_type,
)
from abicheck.extract.headers.pack_index_returns import (
    PackIndexReturn,
    ReturnIndirection,
    wrap_pack_index_return,
)
from abicheck.model.declarations import Function
from abicheck.storage.pack_index_parameters import capture_pack_index_returns
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.pack_index_returns import (
    CONTROL,
    ReturnMode,
    compile_release,
    replay,
    return_profiles,
)
from abiforge.run.single_factors import run
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_pack_index_standard


def test_castxml_pack_return_tracks_ordered_alias_modifiers() -> None:
    ctx = CastxmlParserContext(Element("CastXML"), set(), set())
    ctx.id_map = {
        "pack": Element("Unimplemented", type_class="PackIndexing"),
        "selected": Element("Typedef", type="pack"),
        "scoped": Element("ElaboratedType", type="selected"),
        "alias": Element("Typedef", type="scoped"),
        "qualified": Element("CvQualifiedType", type="alias", const="1"),
        "modified": Element("Typedef", type="qualified"),
        "second_modifier": Element("PointerType", type="modified"),
        "stacked": Element("Typedef", type="second_modifier"),
        "unbounded": Element("ArrayType", type="selected", min="0", max=""),
        "incomplete": Element("Typedef", type="unbounded"),
        "incomplete_ref": Element("ReferenceType", type="incomplete"),
        "missing_bound": Element("ArrayType", type="selected", min="0"),
        "malformed": Element("Typedef", type="missing_bound"),
        "pointer": Element("PointerType", type="selected"),
        "pointee_alias": Element("Typedef", type="pointer"),
        "cycle_a": Element("Typedef", type="cycle_b"),
        "cycle_b": Element("ElaboratedType", type="cycle_a"),
    }
    ctx.vector_spellings["pack"] = "int (*)(char)"
    assert pack_index_return_type(ctx, "alias") == "int (*)(char)"
    assert pack_index_return_type(ctx, "qualified") == "int (*const)(char)"
    assert pack_index_return_type(ctx, "modified") == "int (*const)(char)"
    assert pack_index_return_type(ctx, "stacked") == "int (*const *)(char)"
    assert pack_index_return_type(ctx, "incomplete_ref") == "int (*(&)[])(char)"
    assert pack_index_parameter_type(ctx, "alias") is None
    for unresolved in ("malformed", "cycle_a", "pack"):
        assert pack_index_return_type(ctx, unresolved) is None
    ctx.vector_spellings["pack"] = "int"
    assert pack_index_return_type(ctx, "pointee_alias") == "int *"


@pytest.mark.parametrize(
    ("inner", "outer", "reference"),
    [("&", "&", "&"), ("&", "&&", "&"), ("&&", "&", "&"), ("&&", "&&", "&&")],
)
def test_pack_index_return_collapses_outer_reference(
    inner: ReturnIndirection, outer: ReturnIndirection, reference: str
) -> None:
    target = PackIndexReturn("int (*const)(char)", (inner,))
    assert wrap_pack_index_return(target, outer, ("volatile",)) == (
        f"int (*const {reference})(char)"
    )


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("void (**)(int (*)(char))", None),
        ("int (*const)(char)", "int (*const &)(char)"),
        ("Box<int (*)(char)> *", None),
        ("Box<int (*)(char)> (*)(short)", "Box<int (*)(char)> (*&)(short)"),
        ("int (Owner::*)(char) const", "int (Owner::*&)(char) const"),
        (
            "int (::ns::Owner<Mark<'>'>, Box<int (*)(char)>>::*)(short) const",
            "int (::ns::Owner<Mark<'>'>, Box<int (*)(char)>>::*&)(short) const",
        ),
        ("int (Owner<Token<int (*)(char)>::*)(short)", None),
    ],
)
def test_wrapped_pack_index_returns_use_the_outer_pointer(
    target: str, expected: str | None
) -> None:
    assert wrap_pack_index_return(target, "&") == expected


def test_pack_index_return_combines_pointer_qualifiers_without_changing_method_cv() -> (
    None
):
    assert (
        wrap_pack_index_return(
            "int (Owner::*volatile)(char) const noexcept", "&&", ("const", "volatile")
        )
        == "int (Owner::*const volatile &&)(char) const noexcept"
    )


def test_pack_index_return_extension_discards_conflicting_declarations() -> None:
    missing = Function("probe", "probe", "Alias", is_extern_c=True)
    observed = Function(
        "probe", "probe", "Alias", is_extern_c=True, resolved_pack_index_return="long"
    )
    other = Function(
        "other", "other", "Alias", is_extern_c=True, resolved_pack_index_return="int"
    )
    assert capture_pack_index_returns((observed, other)) == {
        "probe": "long",
        "other": "int",
    }
    for pair in ((missing, observed), (observed, missing)):
        assert capture_pack_index_returns((*pair, other)) == {"other": "int"}


def test_pack_index_return_extension_keeps_overload_symbols() -> None:
    short = Function("probe", "_Z5probes", "Alias", resolved_pack_index_return="int")
    long = Function("probe", "_Z5probel", "Alias", resolved_pack_index_return="long")
    unknown = Function("probe", "_Z5probes", "Alias")
    assert capture_pack_index_returns(iter((short, long))) == {
        short.mangled: "int",
        long.mangled: "long",
    }
    for pair in ((short, unknown), (unknown, short)):
        assert capture_pack_index_returns((*pair, long)) == {long.mangled: "long"}


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    "mode",
    [
        "scalar",
        "callbacks",
        "selected-callbacks",
        "wrapped-callbacks",
        "cv-callbacks",
        "template-owners",
        "alias-chains",
        "decorated-aliases",
        "stacked-aliases",
        "reference-aliases",
    ],
)
def test_pack_index_return_compact_schedule(
    tmp_path: Path, backend: str, mode: ReturnMode, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_pack_index_standard(tmp_path, backend, monkeypatch)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    full = replay(tmp_path, "clang++", backend, mode=mode)
    compact = replay(compact_root, "clang++", backend, reduced=True, mode=mode)
    assert full["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 16
    assert full["compact_rows"] == compact["compact_rows"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(
    "mode",
    [
        "scalar",
        "callbacks",
        "selected-callbacks",
        "wrapped-callbacks",
        "cv-callbacks",
        "template-owners",
        "alias-chains",
        "decorated-aliases",
        "stacked-aliases",
        "reference-aliases",
    ],
)
def test_pack_index_returns_survive_live_and_saved_comparison(
    tmp_path: Path, backend: str, mode: ReturnMode, monkeypatch: pytest.MonkeyPatch
) -> None:
    standard = require_pack_index_standard(tmp_path, backend, monkeypatch)
    flag = f"-std={standard}"
    roots = [tmp_path / name for name in ("before", "after", "same")]
    saved = [root / "snapshot.json" for root in roots]
    legacy = tmp_path / "legacy.json"
    profiles = return_profiles(mode)
    probes = {f"probe_{name}" for name in profiles}
    for root, path, (index, spelling) in zip(
        roots, saved, ((0, 0), (1, 0), (0, 1)), strict=True
    ):
        snapshot = compile_release(
            root, "clang++", flag, backend, index, spelling, mode=mode
        )
        if mode == "cv-callbacks":
            qualifier = ("const", "volatile")[index]
            control = next(
                f for f in snapshot.declarations.functions if f.name == CONTROL
            )
            assert control.resolved_pack_index_return == f"void (*{qualifier} &)(short)"
        elif mode == "template-owners":
            control = next(
                f for f in snapshot.declarations.functions if f.name == CONTROL
            )
            assert (
                control.resolved_pack_index_return
                == "Result (Host<short>::*const &)(char)"
            )
        elif mode == "alias-chains":
            control = next(
                f for f in snapshot.declarations.functions if f.name == CONTROL
            )
            assert control.resolved_pack_index_return == "void (*const &)(short)"
        elif mode == "decorated-aliases":
            control = next(
                f for f in snapshot.declarations.functions if f.name == CONTROL
            )
            assert control.resolved_pack_index_return == "void (*(&)[2])(short)"
        elif mode == "stacked-aliases":
            control = next(
                f for f in snapshot.declarations.functions if f.name == CONTROL
            )
            assert control.resolved_pack_index_return == "void (*(*)[2])(short)"
        elif mode == "reference-aliases":
            control = next(
                f for f in snapshot.declarations.functions if f.name == CONTROL
            )
            assert control.resolved_pack_index_return == "void (*&&)(short)"
        save_snapshot(snapshot, path)
        if index == spelling == 0:
            for function in snapshot.declarations.functions:
                function.resolved_pack_index_return = None
            save_snapshot(snapshot, legacy)

    def live(other: int) -> list[Path | str]:
        return [
            roots[0] / "libprobe.so",
            roots[other] / "libprobe.so",
            "-H",
            f"old={roots[0] / 'api.hpp'}",
            "-H",
            f"new={roots[other] / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            f"compile.std={standard}",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]

    for operands, expect_changes in (
        (live(1), True),
        (saved[:2], True),
        (live(2), False),
        ([saved[0], saved[2]], False),
        ([legacy, saved[1]], False),
    ):
        output = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command("compare", *operands, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode in (0, 4), result.stderr
        if expect_changes:
            assert result.returncode == 4
        changes = {
            row["symbol"]: row
            for row in json.loads(output.read_text(encoding="utf-8"))["changes"]
            if row["kind"] == "func_return_changed"
        }
        assert set(changes) == (probes if expect_changes else set())
        if expect_changes:
            for index, field in enumerate(("old_value", "new_value")):
                checks = ['#include "api.hpp"']
                for shape_name, profile in profiles.items():
                    symbol = f"probe_{shape_name}"
                    actual = changes[symbol][field]
                    assert actual == profile.concrete[index]
                    checks.append(
                        f"using Reported_{symbol} = {actual};\n"
                        f"static_assert(__is_same(decltype(&{symbol}), Reported_{symbol} (*)()));"
                    )
                run(
                    [
                        "clang++",
                        flag,
                        "-pedantic-errors",
                        "-fsyntax-only",
                        "-x",
                        "c++",
                        "-",
                    ],
                    roots[index],
                    "\n".join(checks),
                )
