# SPDX-License-Identifier: Apache-2.0
"""One class under two spellings, and two classes under one short name."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.compare.class_homes import ClassHomes
from abicheck.model import AbiSnapshot, RecordType
from tests.test_source_names_integration import build, compare


def _release(held: dict[str, list[str]], *classes: str) -> AbiSnapshot:
    names = {f"inline-namespace {space}": "" for space in held}
    names |= {
        f"inline-namespace-types {space}": json.dumps(types) if types else ""
        for space, types in held.items()
    }
    return AbiSnapshot(
        library="lib",
        version="1",
        types=[
            RecordType(name=c.rpartition("::")[2], qualified_name=c, kind="struct")
            for c in classes
        ],
        cxx_source_names=names,
    )


@pytest.mark.parametrize(
    ("before", "after", "same"),
    [
        ("n::v1::Base", "n::Base", True),
        ("n::Base", "n::v1::Base", True),
        ("n::v1::Box<n::v1::Arg>", "n::Box<n::v1::Arg>", True),
        ("n::v1::Outer::Base", "n::Outer::Base", True),
        ("n::v1::Base", "n::Outer", False),
        ("n::v1::Base", "Base", False),
        # Nothing says which namespace holds it.
        ("n::v1::Other", "n::Other", False),
    ],
)
def test_a_class_is_known_by_the_namespace_that_holds_it(
    before: str, after: str, same: bool
) -> None:
    side = _release({"n::v1": ["Base", "Box", "Outer"]})
    assert ClassHomes(side, side).one_class(before, after) is same


@pytest.mark.parametrize(
    ("old", "new", "before", "after"),
    [
        # The class moved: another type information object.
        ({"n::v1": ["Base"]}, {"n::v2": ["Base"]}, "n::v1::Base", "n::v2::Base"),
        ({"n::v1": ["Base"]}, {"n::v2": ["Base"]}, "n::Base", "n::Base"),
        ({}, {"n::v1": ["Base"]}, "n::Base", "n::v1::Base"),
        ({"n::v1": ["Base"]}, {}, "n::v1::Base", "n::Base"),
        # An older snapshot does not list what a namespace holds.
        ({"n::v1": []}, {"n::v1": []}, "n::v1::Base", "n::Base"),
    ],
)
def test_a_class_that_moved_is_another_class(
    old: dict[str, list[str]], new: dict[str, list[str]], before: str, after: str
) -> None:
    assert not ClassHomes(_release(old), _release(new)).one_class(before, after)


def test_one_spelling_can_name_two_classes() -> None:
    """Each release declares ``n::Base``, in another inline namespace."""
    old, new = (_release({space: ["Base"]}, "n::Base") for space in ("n::v1", "n::v2"))
    assert not ClassHomes(old, new).one_class("n::Base", "n::Base")
    assert ClassHomes(old, old).one_class("n::Base", "n::Base")


def test_two_classes_of_one_short_name_are_two() -> None:
    held = {"n::v1": ["Base"]}
    both = _release(held, "n::v1::Base", "n::Base")
    assert not ClassHomes(_release(held), both).one_class("n::v1::Base", "n::Base")
    assert ClassHomes(both, both).one_class("n::Base", "n::Base")


_BASE = {
    "plain": "struct Base { int a; };",
    "polymorphic": "struct Base { virtual ~Base() {} int a; };",
}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("base", _BASE)
def test_a_base_that_changes_its_inline_namespace_is_reported(
    tmp_path: Path, base: str
) -> None:
    """``dynamic_cast`` and ``catch`` of an old client look for ``v1::Base``."""
    for side, space in (("old", "v1"), ("new", "v2")):
        where = tmp_path / side
        where.mkdir()
        (where / "api.h").write_text(
            f"namespace n {{ inline namespace {space} {{ {_BASE[base]} }}\n"
            "struct Next : Base { int tail; }; Next *make(); }\n"
        )
        build(where, "n::Next *n::make() { return new Next(); }")
    assert "type_base_changed" in compare(tmp_path, frontend="castxml")
