# SPDX-License-Identifier: Apache-2.0
"""A completion pass ends on its own when a template keeps nesting in itself.

The oracle is the type tree a spelling was printed from, not the spelling."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from defusedxml.ElementTree import fromstring
from hypothesis import given, strategies as st

from abicheck.extract.headers.castxml.specialization_completion import (
    complete_named_specializations,
)
from abicheck.extract.headers.clang.named_specializations import (
    Completion,
    dropped_uncompleted,
    parse_completed,
    uncompleted_names,
)
from abicheck.extract.headers.gcc.named_specializations import acquire_completed
from abicheck.extract.headers.specialization_nesting import (
    MAX_SELF_NESTING,
    CompletedNames,
    followed_names,
)
from abicheck.model.specialization_nesting import self_nesting

_ASSERTED = re.compile(r"sizeof\((.+)\) > 0")

_Tree = tuple[str, list[Any]]
_TREES = st.recursive(
    st.tuples(st.sampled_from(["int", "X", "decltype(1 > 2)"]), st.just([])),
    lambda inner: st.tuples(
        st.sampled_from(["A", "B", "future"]), st.lists(inner, min_size=1, max_size=3)
    ),
    max_leaves=12,
)


def _spell(tree: _Tree, scope: str) -> str:
    name, arguments = tree
    if not arguments:
        return name
    return f"{scope}{name}<{', '.join(_spell(a, 'n::') for a in arguments)}>"


def _depth(tree: _Tree, above: tuple[str, ...] = ()) -> int:
    name, arguments = tree
    if not arguments:
        return 0
    path = (*above, name)
    return max([path.count(name), *(_depth(a, path) for a in arguments)])


@given(_TREES, st.sampled_from(["", "::n::", "::n::v3_15::"]))
def test_the_spelling_is_as_deep_as_its_type(tree: _Tree, scope: str) -> None:
    assert self_nesting(_spell(tree, scope)) == _depth(tree)


@pytest.mark.parametrize(
    ("spelling", "depth"),
    [
        ("::Plain", 0),
        ("::A<int>::B<A<int>>", 1),
        ("::P<A<int>, A<int>>", 1),
        ("::S<int (*)(S<int>), long>", 2),
        ("::A<&X::operator->, A<int>>", 2),
        ("::A<(1 > 2), A<int>>", 2),
        ("::A<(N < 2), A<int>>", 2),
        ("::P<A<int, C<'('>>, A<long, C<'('>>, A<char, C<'('>>>", 1),
        ("""::P<A<C<'\\''>>, A<C<'<'>>, A<A<C<'>'>>>>""", 2),
    ],
)
def test_other_brackets_do_not_count(spelling: str, depth: int) -> None:
    assert self_nesting(spelling) == depth


def test_only_what_a_completed_class_named_can_be_left_out() -> None:
    deep = "::future<future<future<int>>>"
    names = ["::future<future<int>>", deep]
    assert MAX_SELF_NESTING == 2
    assert followed_names(names, first_parse=True) == names
    assert followed_names(names, first_parse=False) == names[:1]


# ``chain`` names one more level of itself each time it is completed; the finite
# chain names other templates and ends.
def _names(asked: set[str], first: str) -> list[str]:
    names = [first]
    while names[-1] in asked:
        last = names[-1]
        if last.startswith("::chain<"):
            names.append(f"::chain<{last[2:]}>")
        elif last != "::L5<int>":
            names.append(f"::L{int(last[3]) + 1}<int>")
        else:
            break
    return names


def _expected(first: str) -> set[str]:
    if first == "::L1<int>":
        return {f"::L{level}<int>" for level in range(1, 6)}
    written = {first}
    return written | {"::chain<int>", "::chain<chain<int>>"} & {
        first,
        f"::chain<{first[2:]}>",
    }


_FIRST = ["::L1<int>", "::chain<int>", "::chain<chain<int>>"]
_WRITTEN_DEEP = "::chain<chain<chain<int>>>"


@pytest.mark.parametrize("first", [*_FIRST, _WRITTEN_DEEP])
def test_castxml_follows_every_finite_chain_and_ends_the_other(
    tmp_path: Path, first: str
) -> None:
    header, out = tmp_path / "api.h", tmp_path / "out.xml"
    header.write_text("")
    out.write_text("")
    runs: list[set[str]] = []

    def document(asked: set[str]) -> Any:
        rows = "".join(
            f'<Struct id="s{i}" name="{name[2:].replace("<", "&lt;")}" context="_1" '
            f'file="f1" {"" if name in asked else "incomplete=" + chr(34) + "1" + chr(34)}/>'
            for i, name in enumerate(_names(asked, first))
        )
        return fromstring(
            f'<CastXML><Namespace id="_1" name="::"/>{rows}'
            f'<File id="f1" name="{header}"/></CastXML>'
        )

    def attempt(path: Path, *, completions: tuple[str, ...]) -> Any:
        asked = {m[1] for line in completions if (m := _ASSERTED.search(line))}
        runs.append(asked)
        path.write_text("")
        return document(asked)

    accepted: list[str] = []
    complete_named_specializations(document(set()), [header], out, attempt, accepted)

    assert set(accepted) == _expected(first)
    assert len(runs) == len(accepted)


@pytest.mark.parametrize("first", [*_FIRST, _WRITTEN_DEEP])
def test_clang_and_gcc_end_where_castxml_does(tmp_path: Path, first: str) -> None:
    header, aggregate = tmp_path / "api.h", tmp_path / "agg.hpp"
    header.write_text("")
    aggregate.write_text("")

    def asked() -> set[str]:
        return set(_ASSERTED.findall(aggregate.read_text()))

    def rows() -> list[dict[str, Any]]:
        return [
            {
                "kind": "record_type",
                "dependent": False,
                "source": str(header),
                "name": name[2:],
                "complete": name in asked(),
            }
            for name in _names(asked(), first)
        ]

    def tree(_: Any) -> dict[str, Any]:
        templates = {}
        for name in _names(asked(), first):
            template, argument = name[2:-1].split("<", 1)
            node = templates.setdefault(
                template,
                {
                    "id": template,
                    "kind": "ClassTemplateDecl",
                    "name": template,
                    "loc": {"file": str(header)},
                    "inner": [
                        {"kind": "TemplateTypeParmDecl", "name": "T"},
                        {
                            "kind": "CXXRecordDecl",
                            "name": template,
                            "completeDefinition": True,
                        },
                    ],
                },
            )
            node["inner"].append(
                {
                    "id": name,
                    "kind": "ClassTemplateSpecializationDecl",
                    "name": template,
                    "inner": [
                        {"kind": "TemplateArgument", "type": {"qualType": argument}}
                    ],
                    **({"completeDefinition": True} if name in asked() else {}),
                }
            )
        return {"kind": "TranslationUnitDecl", "inner": list(templates.values())}

    done = subprocess.CompletedProcess([], 0, "", "")
    completion = Completion([header], aggregate, lambda: done)
    completion.complete(tree(done), tree)
    assert set(completion.accepted) == _expected(first)

    aggregate.write_text("")
    completed = acquire_completed(aggregate, [header], rows)
    assert {"::" + r["name"] for r in completed if r["complete"]} == _expected(first)


def _known(added: str = "", complete: str = "") -> CompletedNames:
    spelled = [tuple(f"::{t}<int>" for t in names) for names in (added, complete)]
    return CompletedNames(spelled[0], (*spelled[0], *spelled[1]))


def test_names_a_caller_gave_are_parsed_once_and_remembered(tmp_path: Path) -> None:
    """The entry then serves the same request, and none that asks for more."""
    header, aggregate = tmp_path / "api.h", tmp_path / "agg.hpp"
    header.write_text("")
    entry, runs = tmp_path / "entry", []

    def run() -> Any:
        runs.append(aggregate.read_text())
        return subprocess.CompletedProcess([], 0, "", "")

    def parse(_: Any) -> dict[str, Any]:
        entry.write_text("{}")
        return tree

    # The compiler left A<int> incomplete all the same: nothing asks again.
    template = {
        "id": "A",
        "kind": "ClassTemplateDecl",
        "name": "A",
        "loc": {"file": str(header)},
        "inner": [
            {"kind": "TemplateTypeParmDecl", "name": "T"},
            {"kind": "CXXRecordDecl", "name": "A", "completeDefinition": True},
            {
                "id": "A<int>",
                "kind": "ClassTemplateSpecializationDecl",
                "name": "A",
                "inner": [{"kind": "TemplateArgument", "type": {"qualType": "int"}}],
            },
        ],
    }
    tree: dict[str, Any] = {"kind": "TranslationUnitDecl", "inner": [template]}
    asked = _known("A", "B")
    completion = Completion([header], aggregate, run)
    first = completion.first(asked.complete)
    assert parse_completed(first, entry, completion, parse, asked) is tree

    assert len(runs) == 1
    assert not dropped_uncompleted(entry, None)
    assert not dropped_uncompleted(entry, _known("B", "C"))
    assert uncompleted_names(tree, [header], entry, asked) == ()
    assert entry.exists()
    assert dropped_uncompleted(entry, _known("C"))
    assert not entry.exists()

    # Without the caller's list, or with a longer one, the tree is searched.
    for known in (None, _known("A", "BC")):
        parse_completed(first, entry, completion, parse, asked)
        assert uncompleted_names(tree, [header], entry, known) == ("::A<int>",)
        assert not entry.exists()


def test_an_unanswered_list_does_not_replace_the_search(tmp_path: Path) -> None:
    """Clang failed for another reason, so it said nothing about any name."""
    header, aggregate = tmp_path / "api.h", tmp_path / "agg.hpp"
    header.write_text("")
    entry = tmp_path / "entry"

    def run() -> Any:
        failed = "static_assert" in aggregate.read_text()
        return subprocess.CompletedProcess([], int(failed), "", "out of memory")

    def parse(_: Any) -> dict[str, Any]:
        entry.write_text("{}")
        return {"kind": "TranslationUnitDecl"}

    completion = Completion([header], aggregate, run)
    known = _known("A")
    first = completion.first(known.complete)
    assert first.returncode == 0
    parse_completed(first, entry, completion, parse, known)
    assert not dropped_uncompleted(entry, known), "searched, so nothing is pending"
