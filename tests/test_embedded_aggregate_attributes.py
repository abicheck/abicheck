# SPDX-License-Identifier: Apache-2.0
"""An attribute on an unnamed union does not hide its members.

Bug class ``extraction.ast_wrapper_chain_traversal``: Clang lists a record's
attributes among its children, and ``#pragma GCC visibility push`` gives every
record one. The reader took the attribute for an unreadable member and dropped
the whole union, so later edits of it went unseen.

The oracle is the same declaration without the attribute.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.extract.headers.clang.embedded_aggregates import _read_members

_FIELDS = [
    {"kind": "FieldDecl", "name": "n", "type": {"qualType": "int"}},
    {"kind": "FieldDecl", "name": "w", "type": {"qualType": "float"}},
]


def _read(children: list[dict]) -> object:
    node = {"tagUsed": "union", "completeDefinition": True, "inner": children}
    return _read_members(node, lambda _: None)


@pytest.mark.parametrize("place", (0, 1, 2))
@pytest.mark.parametrize(
    "attribute",
    ("VisibilityAttr", "TypeVisibilityAttr", "DeprecatedAttr", "MayAliasAttr"),
)
def test_attribute_children_are_not_members(attribute: str, place: int) -> None:
    plain = _read(_FIELDS)
    assert plain is not None
    children = [*_FIELDS]
    children.insert(place, {"kind": attribute})
    assert _read(children) == plain


def test_an_unreadable_member_still_withholds_the_shape() -> None:
    assert _read([*_FIELDS, {"kind": "CXXRecordDecl", "tagUsed": "struct"}]) is None


_HEADER = """
struct S {{
    int id;
    union {attribute} {{ int n; float w; }} u;
    union {{ int a; float b; }};
}};
int use(const struct S *s);
"""


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize("language", ("c", "c++"))
def test_visibility_pragma_keeps_the_shapes(
    tmp_path: Path, backend: str, language: str
) -> None:
    if any(shutil.which(tool) is None for tool in ("clang++", backend)):
        pytest.skip(f"requires clang++ and {backend}")
    plain = _HEADER.format(attribute="")
    headers = {
        "plain": plain,
        "pragma": "#pragma GCC visibility push(default)\n"
        f"{plain}\n#pragma GCC visibility pop\n",
        "attribute": _HEADER.format(attribute='__attribute__((visibility("default")))'),
    }
    shapes = {}
    for name, text in headers.items():
        header = tmp_path / f"{name}.h"
        header.write_text(text)
        out = tmp_path / f"{name}.json"
        result = CliRunner().invoke(
            main,
            [
                "dump",
                "--depth",
                "headers",
                "-H",
                str(header),
                "--set",
                f"compile.lang={language}",
                "--set",
                f"compile.frontend={backend}",
                "-o",
                str(out),
            ],
        )
        assert result.exit_code == 0, result.output
        extensions = json.loads(out.read_text())["sections"]["declarations"][
            "extensions"
        ]
        shapes[name] = {
            key: value for key, value in extensions.items() if "aggregates" in key
        }
    assert shapes["plain"]
    assert shapes["pragma"] == shapes["plain"]
    assert shapes["attribute"] == shapes["plain"]
