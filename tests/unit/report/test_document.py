# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot
from abicheck.report.diff_report import to_json, to_stat_json
from abicheck.report.document import FrozenObject, ReportDocument
from abicheck.report.render_json import render_json


def test_document_takes_an_immutable_defensive_snapshot() -> None:
    source: dict[str, object] = {"summary": {"breaking": 1}, "changes": ["a"]}
    document = ReportDocument.from_mapping(source)

    source["changes"] = []
    source_summary = source["summary"]
    assert isinstance(source_summary, dict)
    source_summary["breaking"] = 0

    assert document.to_mapping() == {
        "summary": {"breaking": 1},
        "changes": ["a"],
    }
    with pytest.raises(FrozenInstanceError):
        document.root = FrozenObject(())  # type: ignore[misc]


def test_projections_cannot_mutate_the_document() -> None:
    document = ReportDocument.from_mapping({"changes": [{"kind": "removed"}]})
    first = document.to_mapping()
    changes = first["changes"]
    assert isinstance(changes, list)
    changes.clear()

    assert document.to_mapping() == {"changes": [{"kind": "removed"}]}


def test_json_projection_preserves_order_and_shape() -> None:
    document = ReportDocument.from_mapping(
        {"report_schema_version": "2.41", "summary": {"total_changes": 0}}
    )

    assert json.loads(render_json(document, indent=2)) == document.to_mapping()


def test_document_rejects_non_json_values() -> None:
    with pytest.raises(TypeError, match="not JSON-compatible"):
        ReportDocument.from_mapping({"bad": object()})


# ``leaf`` left this set with plan slice 7o, which retired it against
# ``root-cause`` on a 129-pair measurement.
@pytest.mark.parametrize("report_mode", ["full", "root-cause"])
def test_every_native_json_mode_crosses_document_boundary(
    monkeypatch: pytest.MonkeyPatch, report_mode: str
) -> None:
    result = compare(AbiSnapshot("lib.so", "1"), AbiSnapshot("lib.so", "2"))
    calls = 0
    original = ReportDocument.from_mapping

    def recording_builder(value: dict[str, object]) -> ReportDocument:
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(ReportDocument, "from_mapping", staticmethod(recording_builder))

    assert json.loads(to_json(result, report_mode=report_mode))["changes"] == []
    assert calls == 1


def test_stat_json_crosses_document_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    result = compare(AbiSnapshot("lib.so", "1"), AbiSnapshot("lib.so", "2"))
    calls = 0
    original = ReportDocument.from_mapping

    def recording_builder(value: dict[str, object]) -> ReportDocument:
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(ReportDocument, "from_mapping", staticmethod(recording_builder))

    assert "changes" not in json.loads(to_stat_json(result))
    assert calls == 1


# ``leaf`` left this set with plan slice 7o, which retired it against
# ``root-cause`` on a 129-pair measurement.
@pytest.mark.parametrize("report_mode", ["full", "root-cause"])
def test_sarif_crosses_document_boundary(
    monkeypatch: pytest.MonkeyPatch, report_mode: str
) -> None:
    from abicheck.sarif import to_sarif_str

    result = compare(AbiSnapshot("lib.so", "1"), AbiSnapshot("lib.so", "2"))
    calls = 0
    original = ReportDocument.from_mapping

    def recording_builder(value: dict[str, object]) -> ReportDocument:
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(ReportDocument, "from_mapping", staticmethod(recording_builder))

    log = json.loads(to_sarif_str(result, report_mode=report_mode))

    assert log["version"] == "2.1.0"
    assert calls == 1


def test_junit_crosses_document_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    from abicheck.junit_report import to_junit_xml
    from abicheck.report import render_xml

    result = compare(AbiSnapshot("lib.so", "1"), AbiSnapshot("lib.so", "2"))
    documents: list[ReportDocument] = []
    original = render_xml.render_xml_document

    def recording_renderer(document: ReportDocument, *, indent: bool = True) -> str:
        documents.append(document)
        return original(document, indent=indent)

    monkeypatch.setattr(render_xml, "render_xml_document", recording_renderer)

    assert to_junit_xml(result).startswith("<?xml")
    assert len(documents) == 1
    assert isinstance(documents[0], ReportDocument)
    assert isinstance(documents[0].root, FrozenObject)
    assert documents[0].to_mapping()["tag"] == "testsuites"


def test_not_comparable_sarif_crosses_document_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-050 D2's refusal log is a report too, so it crosses the boundary."""
    from abicheck.report.render_json import render_mapping_as_json
    from abicheck.sarif import to_sarif_not_comparable

    calls = 0
    original = ReportDocument.from_mapping

    def recording_builder(value: dict[str, object]) -> ReportDocument:
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(ReportDocument, "from_mapping", staticmethod(recording_builder))

    log = json.loads(
        render_mapping_as_json(
            to_sarif_not_comparable("lib.so", "1", "2", "profile_mismatch", "why")
        )
    )

    assert log["runs"][0]["invocations"][0]["executionSuccessful"] is False
    assert calls == 1


def test_junit_projection_does_not_mutate_the_suite_it_renders() -> None:
    """A projection cannot reach back into what it was handed (ADR-061 D9)."""
    import xml.etree.ElementTree as ET

    from abicheck.junit_report import _to_xml_string

    root = ET.Element("testsuites")
    ET.SubElement(root, "testsuite", {"name": "lib.so"})

    rendered = _to_xml_string(root)

    assert "<testsuite" in rendered
    assert root.text is None and root[0].tail is None
