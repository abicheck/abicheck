"""CastXML retains CTAD-selected class template specializations in returns."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.extract.headers.castxml.deduced_returns import clang_deduced_returns
from abicheck.model import Fact
from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.single_factors import run
from formal.experiments.simple_template_names import build
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.parametrize(
    ("triple", "asm_label", "symbol", "expected"),
    (
        ("x86_64-apple-darwin", False, "__Z5firstv", {"_Z5firstv": "Box<int>"}),
        ("x86_64-apple-darwin", True, "__Z5firstv", {}),
        ("x86_64-unknown-linux-gnu", False, "__Z5firstv", {}),
        ("x86_64-unknown-linux-gnu", False, "_Z5firstv", {"_Z5firstv": "Box<int>"}),
    ),
)
def test_deduced_return_join_respects_target_and_asm_label(
    triple, asm_label, symbol, expected
) -> None:
    declaration = {
        "kind": "FunctionDecl",
        "mangledName": symbol,
        "type": {"qualType": "Box<int> ()"},
        "inner": [{"kind": "AsmLabelAttr"}] if asm_label else [],
    }
    assert (
        clang_deduced_returns(declaration, frozenset({"_Z5firstv"}), triple) == expected
    )


def test_deduced_return_join_declines_conflicting_explicit_spellings() -> None:
    def declaration(symbol: str, spelling: str, *, implicit: bool = False) -> dict:
        return {
            "kind": "FunctionDecl",
            "mangledName": symbol,
            "isImplicit": implicit,
            "type": {"qualType": spelling},
        }

    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            declaration("_Z5firstv", "Box<int> ()"),
            declaration("_Z5firstv", "Box<long> ()"),
            declaration("_Z6secondv", "Box<int> ()"),
            declaration("_Z6secondv", "Box<long> ()", implicit=True),
            declaration("_Z5emptyv", ""),
        ],
    }
    assert clang_deduced_returns(
        root, frozenset({"_Z5firstv", "_Z6secondv", "_Z5emptyv"})
    ) == {"_Z6secondv": "Box<int>"}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers")
@pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("clang++", "castxml", "nm")),
    reason="requires Clang, CastXML and binutils",
)
def test_ctad_returns_survive_castxml_comparison(tmp_path: Path) -> None:
    old, equivalent, new = [
        build(tmp_path / label, state, "clang++", "-std=c++17", "castxml")[0]
        for label, state in (
            ("old", (1, 0, 0)),
            ("equivalent", (1, 0, 3)),
            ("new", (0, 0, 1)),
        )
    ]

    def compare(*operands: str | Path, bodies: bool = False) -> tuple[int, str, list]:
        output = tmp_path / "report.json"
        result = run(
            abicheck_command("compare", *operands, "-o", f"json={output}"),
            tmp_path,
            check=False,
        )
        assert output.is_file(), result.stderr
        report = json.loads(output.read_text(encoding="utf-8"))
        return (
            result.returncode,
            report["verdict"],
            sorted(
                (c["kind"], c["symbol"], c["old_value"], c["new_value"])
                for c in report["changes"]
                if c["kind"] != "inline_body_changed" or bodies
            ),
        )

    expected = (
        4,
        "BREAKING",
        [
            (
                "deduction_guide_set_changed",
                "Box",
                "Box: auto (char) -> Box<int>; Box: auto (int) -> Box<long>",
                "Box: auto (char) -> Box<int>; Box: auto (int) -> Box<int>",
            ),
            ("func_return_changed", "_Z5firstv", "Box<long>", "Box<int>"),
            ("template_return_type_changed", "_Z5firstv", "Box<long>", "Box<int>"),
        ],
    )
    assert compare(old, new) == expected
    # ``Box(1)`` became ``Box{1}`` in both functions.
    assert {
        symbol
        for kind, symbol, *_ in compare(old, new, bodies=True)[2]
        if kind == "inline_body_changed"
    } == {"first", "second"}
    assert compare(old, equivalent, bodies=True) == (0, "NO_CHANGE", [])

    assert (
        compare(
            old.parent / "libboxes.so",
            new.parent / "libboxes.so",
            "--header",
            f"old={old.parent / 'api.hpp'}",
            "--header",
            f"new={new.parent / 'api.hpp'}",
            "--set",
            "compile.frontend=castxml",
            "--set",
            "compile.std=c++17",
        )
        == expected
    )

    legacy = load_snapshot(old)
    first = next(
        function
        for function in legacy.declarations.functions
        if function.name == "first"
    )
    first.return_type = "Unimplemented"
    first.return_type_identities_fact = Fact.present(())
    # The version that wrote "Unimplemented" recorded no canonical types.
    legacy.cxx_source_names = None
    stale = tmp_path / "legacy.json"
    save_snapshot(legacy, stale)
    code, verdict, findings = compare(stale, old)
    assert (code, verdict) == (0, "COMPATIBLE_WITH_RISK")
    assert findings == [
        ("func_return_changed", "_Z5firstv", "Unimplemented", "Box<long>")
    ]
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert (
        report["changes"][0]["modulation_rule"] == "castxml_unresolved_return_spelling"
    )
