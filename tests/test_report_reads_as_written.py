"""What a reader (or GitHub) is shown is what the report states.

Five defects found by reading real reports: white text on a white table, a
review group whose name GitHub drops as an HTML tag, an annotation on a file
called ``[L5_SOURCE_GRAPH]``, a source-depth run described as
``header_aware``, and one removed function counted once per library sharing its
header. Each test states the class over many inputs and reads the *output* back
(a CSS cascade, a CommonMark parse, the emitted location), never the helper
that produced it.
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from click.testing import CliRunner
from markdown_it import MarkdownIt

from abicheck.annotations import annotation_report_entries
from abicheck.buildsource.model import DataLayer
from abicheck.checker import Change, DiffResult, Verdict
from abicheck.checker_policy import ChangeKind
from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.model.evidence_boundary import file_location
from abicheck.pr_comment import build_model
from abicheck.pr_comment_render import render_comment
from abicheck.report.change_summary import change_counts_to_dict, summarize_changes
from abicheck.sarif import to_sarif
from abicheck.serialization import snapshot_to_json

# -- 1. Every text of an HTML report contrasts with its background -----------

_VOID = {"meta", "br", "hr", "img", "input", "link", "col"}
_NAMED = {"white": "#ffffff", "black": "#000000"}


def _rgb(value: str) -> tuple[int, ...] | None:
    value = _NAMED.get(value.strip(), value.strip())
    if re.fullmatch(r"#[0-9a-fA-F]{3}", value):
        value = "#" + "".join(ch * 2 for ch in value[1:])
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return None
    return tuple(int(value[i : i + 2], 16) for i in (1, 3, 5))


def _declarations(text: str) -> dict[str, tuple[int, ...]]:
    found = {}
    for part in text.split(";"):
        name, _, value = part.partition(":")
        rgb = _rgb(value)
        if rgb is not None and name.strip() in {"color", "background"}:
            found[name.strip()] = rgb
    return found


def _luminance(rgb: tuple[int, ...]) -> float:
    parts = [
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        for c in (v / 255 for v in rgb)
    ]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def _contrast(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class _Cascade(HTMLParser):
    """Resolves inherited colour and background for every text node."""

    def __init__(self, css: str) -> None:
        super().__init__()
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        self.rules = [
            (selector.strip().split(), _declarations(body))
            for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
            for selector in selectors.split(",")
            if ":" not in selector and ">" not in selector
        ]
        self.stack: list[tuple[str, set[str], tuple[int, ...], tuple[int, ...]]] = []
        self.texts: list[tuple[str, float]] = []

    @staticmethod
    def _matches(simple: str, tag: str, classes: set[str]) -> bool:
        name, *wanted = simple.split(".")
        return (not name or name == tag) and set(wanted) <= classes

    def handle_starttag(self, tag, attrs):  # type: ignore[no-untyped-def]
        if tag in _VOID:
            return
        values = dict(attrs)
        classes = set((values.get("class") or "").split())
        chain = [(t, c) for t, c, _, _ in self.stack]
        color, background = (
            self.stack[-1][2:] if self.stack else ((0, 0, 0), (255, 255, 255))
        )
        matched = []
        for order, (parts, style) in enumerate(self.rules):
            if not parts or not self._matches(parts[-1], tag, classes):
                continue
            ancestors = iter(chain)
            if all(
                any(self._matches(p, t, c) for t, c in ancestors) for p in parts[:-1]
            ):
                weight = sum(p.count(".") for p in parts), len(parts), order
                matched.append((weight, style))
        styles = [style for _, style in sorted(matched, key=lambda m: m[0])]
        for style in [*styles, _declarations(values.get("style") or "")]:
            color = style.get("color", color)
            background = style.get("background", background)
        self.stack.append((tag, classes, color, background))

    def handle_endtag(self, tag):  # type: ignore[no-untyped-def]
        while self.stack and self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data):  # type: ignore[no-untyped-def]
        if data.strip() and self.stack and self.stack[-1][0] not in {"style", "script"}:
            _, _, color, background = self.stack[-1]
            self.texts.append((data.strip(), _contrast(color, background)))


def _unreadable(html: str) -> list[tuple[str, float]]:
    cascade = _Cascade("".join(re.findall(r"<style>(.*?)</style>", html, re.S)))
    cascade.feed(html)
    assert len(cascade.texts) > 10
    return [(text, round(ratio, 2)) for text, ratio in cascade.texts if ratio < 2]


@pytest.mark.parametrize(
    "page",
    sorted((Path(__file__).parent / "golden" / "html_template").glob("*.html")),
    ids=lambda p: p.stem,
)
def test_no_html_report_text_blends_into_its_background(page: Path) -> None:
    assert _unreadable(page.read_text(encoding="utf-8")) == []


def test_library_files_table_of_a_live_report_is_readable(tmp_path: Path) -> None:
    out = tmp_path / "r.html"
    paths = []
    for side, names in (("old", ("a", "b")), ("new", ("a",))):
        paths.append(_write(tmp_path / f"{side}.json", "liba.so", names, "a.h"))
    CliRunner().invoke(main, ["compare", *map(str, paths), "-o", f"html={out}"])
    assert _unreadable(out.read_text(encoding="utf-8")) == []


def test_the_cascade_sees_white_text_on_a_white_panel() -> None:
    """Negative control: the oracle itself can go red."""
    html = (
        "<style>.h{background:#000;color:#fff}.p{background:#fff}</style>"
        "<div class='h'>" + "<b>ok</b>" * 12 + "<div class='p'>lost</div></div>"
    )
    assert [text for text, _ in _unreadable(html)] == ["lost"]


# -- 2. A name in the PR comment is visible after GitHub renders it ----------

_NAMES = [
    "<surface>",
    "<bundle>",
    "Box<int>",
    "std::map<std::string, Item*>",
    "ns::operator|",
    "ns::operator<<",
    "_leading_and_trailing_",
    "a*b*c",
    "f(int&&)",
]


class _Visible(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.text = ""

    def handle_data(self, data):  # type: ignore[no-untyped-def]
        self.text += data


def _visible(markdown: str) -> str:
    reader = _Visible()
    reader.feed(MarkdownIt("commonmark").enable("table").render(markdown))
    return reader.text


def _comment_report(name: str) -> dict:
    change = {
        "kind": "func_removed",
        "symbol": "f",
        "severity": "breaking",
        "description": f"detail {name} end",
        "impact": f"impact {name} end",
        "remediation": f"fix {name} end",
    }
    return {
        "library": "liba.so",
        "old_version": "1",
        "new_version": "2",
        "verdict": "BREAKING",
        "changes": [change],
        "review_groups": [
            {"display_name": name, "transition": "removed", "gating_findings": 1}
        ],
        "coverage_warnings": [f"limit {name} end"],
    }


@pytest.mark.parametrize("name", _NAMES)
@pytest.mark.parametrize("detail", ["standard", "full"])
def test_a_name_survives_rendering_wherever_the_comment_writes_it(
    name: str, detail: str
) -> None:
    text = _visible(
        render_comment(build_model(_comment_report(name)), sha="a", detail=detail)
    )
    assert f"{name} — removed" in text
    assert f"limit {name} end" in text
    assert f"detail {name} end" in text


# -- 3. A location handed to a tool names a file, or is absent ---------------

_TAGS = [f"[{layer.value.upper()}]" for layer in DataLayer]


def _located(location: str | None) -> DiffResult:
    change = Change(
        ChangeKind.FUNC_REMOVED, "f", "removed: f", source_location=location
    )
    return DiffResult(
        old_version="1",
        new_version="2",
        library="liba.so",
        changes=[change],
        verdict=Verdict.BREAKING,
    )


def _emitted(location: str | None) -> tuple[str, str]:
    result = _located(location)
    (entry,) = annotation_report_entries(result)
    (finding,) = to_sarif(result)["runs"][0]["results"]
    physical = finding["locations"][0]["physicalLocation"]
    return str(entry["annotation"]), json.dumps(physical)


@pytest.mark.parametrize("tag", _TAGS)
def test_a_bare_evidence_tag_is_emitted_like_no_location(tag: str) -> None:
    assert _emitted(tag) == _emitted(None)


@pytest.mark.parametrize(
    ("tag", "path"),
    [
        (tag, path)
        for tag in _TAGS
        for path in ("include/a.h", "include/a.h:3", "src/[id]/a.h:9", "C:\\inc\\a.h:4")
    ],
)
def test_a_tagged_path_is_emitted_like_the_path_alone(tag: str, path: str) -> None:
    assert _emitted(f"{path} {tag}") == _emitted(path)
    assert file_location(path) == path


@pytest.mark.parametrize("pseudo", ["<built-in>", "<command-line>:1", "", None])
def test_a_compiler_pseudo_file_is_no_file(pseudo: str | None) -> None:
    assert _emitted(pseudo) == _emitted(None)


# -- 4. The comment states the depth the run reached -------------------------


@pytest.mark.parametrize("depth", ["binary", "headers", "build", "source"])
@pytest.mark.parametrize("status", ["present", "partial", "not_collected"])
def test_the_comment_states_the_reached_depth_and_its_sources(
    depth: str, status: str
) -> None:
    report = _comment_report("f") | {
        "evidence_tier": "header_aware",
        "evidence_tiers": ["elf", "header"],
        "analysis_assurance": {"effective_depth": depth},
        "layer_coverage": [
            {"layer": "L2", "status": "present"},
            {"layer": "L3_build", "status": "present"},
            {"layer": "L4_source_abi", "status": status},
        ],
    }
    body = render_comment(build_model(report), sha="a")
    assert f"Analysis depth: `{depth}`" in body
    assert "header_aware" not in body
    assert "L3 build data" in body
    # A partial row may be a failed extraction: named, never as evidence held.
    evidence, _, incomplete = body.partition("Incomplete evidence: ")
    assert ("L4 source facts" in evidence) is (status == "present")
    assert ("L4 source facts" in incomplete) is (status == "partial")


def test_a_report_without_assurance_keeps_its_headline_tier() -> None:
    report = _comment_report("f") | {"evidence_tier": "dwarf_aware"}
    assert "Analysis depth: `dwarf_aware`" in render_comment(
        build_model(report), sha="a"
    )


# -- 5. One declaration's change is one row however many libraries share it --


def _write(path: Path, library: str, names: tuple[str, ...], header: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    functions = [
        Function(
            name=name,
            mangled=name,
            return_type="int",
            params=[],
            visibility=Visibility.PUBLIC,
            source_location=f"{header}:{ord(name[0])}",
        )
        for name in names
    ]
    snapshot = AbiSnapshot(
        library=library, version="1", from_headers=True, functions=functions
    )
    path.write_text(snapshot_to_json(snapshot), encoding="utf-8")
    return path


def _functions_removed(tmp_path: Path, headers: dict[str, str]) -> tuple[int, dict]:
    for lib, header in headers.items():
        _write(tmp_path / "old" / f"{lib}.json", f"{lib}.so", ("a", "b", "c"), header)
        _write(tmp_path / "new" / f"{lib}.json", f"{lib}.so", ("a",), header)
    args = ["compare", str(tmp_path / "old"), str(tmp_path / "new"), "-o", "json=-"]
    doc = json.loads(CliRunner().invoke(main, args).stdout)
    summary = build_model(doc).change_summary
    assert summary is not None
    assert summary.counted == sum(row.total for row in summary.rows)
    assert summary.counted + summary.repeated == doc["change_counts"]["counted"]
    (row,) = [r for r in summary.rows if r.entity == "function"]
    return row.removed, doc


@pytest.mark.parametrize("n", [1, 2, 3, 5])
def test_a_shared_header_counts_each_removed_function_once(
    tmp_path: Path, n: int
) -> None:
    removed, doc = _functions_removed(tmp_path, {f"lib{i}": "sdk.h" for i in range(n)})
    assert removed == 2
    note = "report the same declaration for another library"
    assert (note in render_comment(build_model(doc), sha="a")) is (n > 1)


def test_same_name_in_unrelated_headers_stays_separate(tmp_path: Path) -> None:
    removed, _ = _functions_removed(tmp_path, {f"lib{i}": f"{i}.h" for i in range(3)})
    assert removed == 6


def _member(kinds: list[str], *, counted: list[str] | None = None) -> dict:
    entries = [{"kind": k, "symbol": "f", "source_location": "a.h:1"} for k in kinds]
    pool = [{"kind": k} for k in (counted if counted is not None else kinds)]
    return {
        "library": "x",
        "change_counts": change_counts_to_dict(summarize_changes(pool)),
        "surface_changes": {"modifications": entries},
    }


def _modified(members: list[dict]) -> int:
    pool = [
        {"entity": row["entity"], "operation": "modified"}
        for m in members
        for row in m["change_counts"]["rows"]
        for _ in range(row["modified"])
    ]
    counts = change_counts_to_dict(summarize_changes(pool))
    summary = build_model(
        {"libraries": members, "change_counts": counts, "verdict": "BREAKING"}
    ).change_summary
    assert summary is not None
    return summary.counted


def test_two_findings_about_one_function_in_one_library_stay_two() -> None:
    both = ["func_return_changed", "func_params_changed"]
    assert _modified([_member(both)]) == 2
    assert _modified([_member(both), _member(both)]) == 2


def test_a_group_the_surface_list_does_not_account_for_is_not_folded() -> None:
    odd = _member(["func_return_changed"] * 2, counted=["func_return_changed"])
    assert _modified([odd, _member(["func_return_changed"])]) == 2


def test_a_member_that_counted_nothing_in_a_group_blocks_its_folding() -> None:
    """A listed finding its member did not count must not be subtracted."""
    changed = ["func_return_changed"]
    uncounted = _member(changed, counted=[])
    assert _modified([_member(changed), uncounted]) == 1


def test_an_aggregate_with_a_missing_target_keeps_the_repeat_note(
    tmp_path: Path,
) -> None:
    _, release = _functions_removed(tmp_path, {"liba": "sdk.h", "libb": "sdk.h"})
    (tmp_path / "linux.json").write_text(json.dumps(release), encoding="utf-8")
    targets = [
        {
            "target_id": name,
            "state": "analyzed",
            "compatibility_verdict": "BREAKING",
            "report_path": f"{name}.json",
        }
        for name in ("linux", "gone")
    ]
    document = {"aggregate_schema_version": "1.4", "targets": targets}
    summary = build_model(document, report_dir=tmp_path).change_summary
    assert summary is not None
    assert summary.exact is False
    assert summary.repeated == 2
