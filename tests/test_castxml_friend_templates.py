# SPDX-License-Identifier: Apache-2.0
"""A header-visible access grant can disappear without any symbol changes."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.dumper import dump
from abicheck.extract.headers.castxml.clang_semantics import SEMANTICS_ATTR
from abicheck.extract.headers.castxml.context import CastxmlParserContext
from abicheck.extract.headers.castxml.template_records import friend_templates
from abicheck.extract.headers.clang.friend_template_grants import (
    record_friend_template_grants,
)
from abicheck.serialization import load_snapshot, save_snapshot

_HEADER = """
namespace api {
template<class> struct Reader;
struct Box { private: int value = 42; GRANT };
}
namespace unrelated { struct Box {}; }
extern "C" int value();
"""
_CLIENT = """
#include "api.hpp"
namespace api {
template<class T> struct Reader { int read(Box box) { return box.value; } };
}
int main() { return api::Reader<int>{}.read({}) != 42; }
"""


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or not all(shutil.which(tool) for tool in ("g++", "castxml", "clang++")),
    reason="Linux stripped C++ library and CastXML with its optional Clang join",
)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_stripped_friend_removal_follows_client_access(
    tmp_path: Path, backend: str
) -> None:
    snapshots = {}
    for side, grant in (
        ("old", "template<class> friend struct Reader;"),
        ("new", ""),
        ("control", "template<typename T> friend class Reader;"),
    ):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(_HEADER.replace("GRANT", grant), encoding="utf-8")
        compiler = ["g++", "-std=c++20", "-O2", "-g0", "-x", "c++"]
        library = root / "libvalue.so"
        subprocess.run(
            [*compiler, "-s", "-shared", "-fPIC", "-", "-o", library],
            input='#include "api.hpp"\nint value() { return 42; }',
            cwd=root,
            text=True,
            check=True,
            timeout=30,
        )
        client = subprocess.run(
            [*compiler, "-fsyntax-only", "-"],
            input=_CLIENT,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if side == "new":
            assert client.returncode != 0 and "private" in client.stderr
        else:
            assert client.returncode == 0, client.stderr
        snapshot = dump(
            library, [header], header_backend=backend, gcc_options="-std=c++20"
        )
        path = root / "snapshot.json"
        save_snapshot(snapshot, path)
        snapshots[side] = load_snapshot(path)

    result = compare(snapshots["old"], snapshots["new"])
    assert result.verdict == Verdict.API_BREAK
    assert [(c.kind, c.symbol, c.old_value) for c in result.changes] == [
        (ChangeKind.CLASS_TEMPLATE_FRIEND_REMOVED, "api::Box", "api::Reader")
    ]
    assert not compare(snapshots["old"], snapshots["control"]).changes


def test_only_unambiguous_friend_sets_are_observed() -> None:
    def record(owner: str, parent: str | None = None) -> dict:
        item = dict(
            kind="CXXRecordDecl", name=owner, completeDefinition=True, tagUsed="struct"
        )
        if parent:
            friend = dict(
                kind="ClassTemplateDecl", name="Reader", parentDeclContextId=parent
            )
            item["inner"] = [dict(kind="FriendDecl", inner=[friend])]
        return item

    root = {
        "kind": "TranslationUnitDecl",
        "id": "tu",
        "inner": [
            record("Box", "detail"),
            record("Other", "tu"),
            record("Empty"),
            record("Incomplete") | {"completeDefinition": False},
            record("Unknown", "missing"),
            record("Duplicate"),
            record("Duplicate", "tu"),
            {"kind": "ClassTemplateDecl", "inner": [record("Pattern")]},
            {"kind": "NamespaceDecl", "inner": [record("Anonymous")]},
            {"kind": "NamespaceDecl", "id": "detail", "name": "detail"},
        ],
    }
    names = {
        "Box",
        "Empty",
        "Incomplete",
        "Unknown",
        "Duplicate",
        "Pattern",
        "Anonymous",
    }
    assert record_friend_template_grants(root, names) == {
        "Box": ("detail::Reader",),
        "Empty": (),
    }


def test_native_inventory_takes_precedence_and_missing_evidence_stays_unknown() -> None:
    root = Element("CastXML")
    SubElement(root, "Namespace", id="_1", name="::")
    box = SubElement(root, "Struct", id="_2", name="Box", context="_1")
    assert friend_templates(CastxmlParserContext(root, set(), set()), box) is None
    root.set(SEMANTICS_ATTR, '{"friend_template_grants":{"Box":["Reader"]}}')
    ctx = CastxmlParserContext(root, set(), set())
    assert friend_templates(ctx, box) == ("Reader",)
    box.set("incomplete", "1")
    assert friend_templates(ctx, box) is None
    box.set("incomplete", "0")
    box.set("friend_templates", "missing")
    assert friend_templates(ctx, box) is None
    box.set("friend_templates", "")
    assert friend_templates(ctx, box) == ()
