# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from pathlib import Path
from subprocess import CompletedProcess
from xml.etree.ElementTree import Element, SubElement

import pytest

from abicheck.checker import compare
from abicheck.extract.header_ast_fields import read_header_ast
from abicheck.extract.headers.castxml import probe
from abicheck.extract.headers.castxml.clang_semantics import SEMANTICS_ATTR
from abicheck.extract.headers.castxml.dumper import _CastxmlParser
from abicheck.extract.headers.castxml.template_evidence import NATIVE_TEMPLATE_EVIDENCE
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot

PUBLIC_GUIDE = ("api::Box: auto (int) -> Box<int>", "api::Box", "/inc/api.hpp")


def _parser(root: Element) -> _CastxmlParser:
    return _CastxmlParser(
        root,
        set(),
        set(),
        public_header_paths=["/inc/api.hpp"],
        no_binary_evidence=True,
    )


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("guide", [False, True])
def test_empty_native_guide_inventory_is_distinct_from_legacy_missing(
    native: bool, guide: bool
) -> None:
    root = Element("CastXML")
    root.set(SEMANTICS_ATTR, json.dumps({"deduction_guides": [PUBLIC_GUIDE]}))
    if native:
        root.set(NATIVE_TEMPLATE_EVIDENCE, "1")
    if guide:
        SubElement(root, "File", id="f1", name=PUBLIC_GUIDE[2])
        SubElement(root, "Namespace", id="_1", name="api")
        SubElement(root, "ClassTemplate", id="_2", name="Box", context="_1")
        SubElement(
            root,
            "DeductionGuide",
            template="_2",
            file="f1",
            line="9",
            type_spelling="auto (long) -> Box<long>",
        )
    expected = (
        [("api::Box: auto (long) -> Box<long>", "api::Box", PUBLIC_GUIDE[2])]
        if guide
        else ([] if native else [PUBLIC_GUIDE])
    )
    assert _parser(root).deduction_guide_entries() == expected


@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [
        ("implicit", "explicit", True),
        ("head", "trailing", True),
        ("head", "renamed", False),
        ("head", "structural", False),
        ("structural", "head", False),
        ("implicit", "structural", True),
        ("implicit", "false", False),
    ],
)
def test_deduction_guide_contracts_survive_snapshot_reload(
    tmp_path: Path, before: str, after: str, changed: bool
) -> None:
    def snapshot(case: str, path: Path) -> AbiSnapshot:
        root = Element("CastXML")
        if case == "structural":
            entries = [
                (
                    "api::Box: auto (type-param-0) -> Box<type-param-0>\n"
                    "  constrained requires:some-structural-expression",
                    "api::Box",
                    PUBLIC_GUIDE[2],
                )
            ]
            root.set(SEMANTICS_ATTR, json.dumps({"deduction_guides": entries}))
        else:
            param = "U" if case == "renamed" else "T"
            SubElement(root, "File", id="f1", name=PUBLIC_GUIDE[2])
            SubElement(root, "Namespace", id="_1", name="api")
            SubElement(root, "ClassTemplate", id="_2", name="Box", context="_1")
            guide = SubElement(
                root,
                "DeductionGuide",
                template="_2",
                file="f1",
                line="9",
                type_spelling=f"auto ({param}) -> Box<{param}>",
            )
            SubElement(guide, "TemplateParameter", name=param)
            if case in {"head", "trailing", "renamed"}:
                SubElement(
                    guide,
                    "Constraint",
                    position="trailing" if case == "trailing" else "template-head",
                    expression=f"sizeof({param}) > 1",
                )
            elif case == "explicit":
                guide.set("explicit", "1")
            elif case == "false":
                guide.set("explicit_condition", "false")
        facts = read_header_ast(_parser(root), "castxml")
        save_snapshot(
            AbiSnapshot(
                "lib.so",
                "1",
                cxx_deduction_guides=facts.cxx_deduction_guides,
                cxx_concept_constraints={},
            ),
            path,
        )
        return load_snapshot(path)

    result = compare(
        snapshot(before, tmp_path / "old.json"),
        snapshot(after, tmp_path / "new.json"),
    )
    assert [
        row.symbol
        for row in result.changes
        if row.kind.value == "deduction_guide_set_changed"
    ] == (["api::Box"] if changed else [])
    gaps = [
        note
        for note in result.analysis_assurance.notes
        if "Deduction guide constraints" in note
    ]
    if {before, after} == {"head", "structural"}:
        assert result.analysis_assurance.status == "partial"
        (gap,) = gaps
        assert "api::Box: auto (type-param-0) -> Box<type-param-0>" in gap
        assert (
            "old XML text, new structural AST"
            if before == "head"
            else "old structural AST, new XML text"
        ) in gap
        assert gap in result.coverage_warnings
    else:
        assert not gaps


def test_defined_does_not_promote_a_public_forward_with_private_definition() -> None:
    root = Element("CastXML")
    SubElement(root, "File", id="f1", name=PUBLIC_GUIDE[2])
    for name, defined in (
        ("Forward", "0"),
        ("PrivateDefinition", "1"),
        ("Complete", "1"),
        ("Legacy", ""),
    ):
        SubElement(
            root, "ClassTemplate", name=name, defined=defined, file="f1", line="9"
        )
    parser = _parser(root)
    assert parser.defined_class_templates(None) is None
    assert parser.defined_class_templates(
        {"Forward": True, "Complete": True, "Legacy": True}
    ) == {"Complete": True, "Legacy": True}


def test_header_observation_uses_public_definition_scope() -> None:
    root = Element("CastXML")
    root.set(
        SEMANTICS_ATTR,
        json.dumps(
            {
                "class_template_arities": [
                    ["Forward", 1, PUBLIC_GUIDE[2], True],
                    ["Complete", 2, PUBLIC_GUIDE[2], True],
                ]
            }
        ),
    )
    SubElement(root, "File", id="f1", name=PUBLIC_GUIDE[2])
    SubElement(root, "ClassTemplate", name="Forward", defined="0", file="f1", line="1")
    SubElement(root, "ClassTemplate", name="Complete", defined="1", file="f1", line="2")
    observation = read_header_ast(_parser(root), "castxml")
    assert observation.class_template_min_args == {"Forward": 1, "Complete": 2}
    assert observation.class_template_defined == {"Complete": True}


@pytest.mark.parametrize(
    ("effective", "joined", "expected"),
    [("1", False, True), ("0", True, False), (None, True, True), (None, False, False)],
)
def test_specialized_function_reads_native_noexcept_before_fallback(
    effective: str | None, joined: bool, expected: bool
) -> None:
    root = Element("CastXML")
    root.set(SEMANTICS_ATTR, json.dumps({"noexcept": {"_Z3apiIiEvT_": joined}}))
    SubElement(root, "File", id="f1", name=PUBLIC_GUIDE[2])
    SubElement(root, "Namespace", id="_1", name="::")
    SubElement(root, "FunctionTemplate", id="_2", context="_1", name="api")
    SubElement(root, "FundamentalType", id="_3", name="void")
    function = SubElement(
        root,
        "Function",
        id="_4",
        context="_1",
        file="f1",
        line="9",
        template="_2",
        name="api",
        returns="_3",
        mangled="_Z3apiIiEvT_",
    )
    if effective is not None:
        function.set("effective_noexcept", effective)
    (row,) = _parser(root).parse_functions()
    assert row.is_noexcept is expected
    assert row.is_noexcept_fact.value is expected


def test_native_probe_memo_rechecks_after_executable_replacement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    executable = tmp_path / "castxml"
    executable.write_text("release")
    calls = 0

    def run(_arguments: list[str], **_kwargs: object) -> CompletedProcess[str]:
        nonlocal calls
        calls += 1
        elements = (
            '<ClassTemplate defined="1"/><DeductionGuide/>'
            if executable.read_text() == "development"
            else ""
        )
        return CompletedProcess([], 0, f"<CastXML>{elements}</CastXML>")

    monkeypatch.setattr(probe.deadline, "run_bounded", run)
    monkeypatch.delenv("ABICHECK_REFERENCE_MODE", raising=False)
    supports = probe.castxml_supports_native_template_evidence
    assert supports(str(executable)) is False
    assert supports(str(executable)) is False
    assert calls == 1
    executable.write_text("development")
    assert supports(str(executable)) is True
    assert calls == 2
    monkeypatch.setenv("ABICHECK_REFERENCE_MODE", "1")
    assert supports(str(executable)) is True
    assert calls == 3


@pytest.mark.parametrize(
    "failure",
    [
        CompletedProcess([], 1, "unsupported option"),
        CompletedProcess([], 0, "<CastXML"),
        FileNotFoundError("castxml"),
        probe.deadline.DeadlineExceeded(-1),
    ],
)
def test_unavailable_native_probe_preserves_the_legacy_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failure: CompletedProcess[str] | Exception,
) -> None:
    executable = tmp_path / "castxml"
    executable.touch()

    def run(_arguments: list[str], **_kwargs: object) -> CompletedProcess[str]:
        if isinstance(failure, Exception):
            raise failure
        return failure

    monkeypatch.setattr(probe.deadline, "run_bounded", run)
    assert not probe.castxml_supports_native_template_evidence(str(executable))
    if isinstance(failure, Exception):
        assert not probe.castxml_source_options(str(executable))
