# SPDX-License-Identifier: Apache-2.0
"""Skipping text with no C++20 spelling must not change what the scan finds."""

from __future__ import annotations

import random

import pytest

from abicheck import dumper_ast_config_cpp20 as cpp20

_LINES = [
    "int f(int);",
    "/* concept */ int g;",
    "// requires",
    "struct concept {};",
    "typedef int requires;",
    "enum consteval { a };",
    "template <class T> concept C = true;",
    "template <class T> requires C<T> void h(T);",
    "consteval int one() { return 1; }",
    "constinit int two = 2;",
    "con\\\nstinit int three = 3;",
    "conc\\\nept int_like;",
    "void k(auto x);",
    "void k(C auto x);",
    "au\\\nto v = 1;",
    "void m(std::integral auto x);",
    "template <std::integral T> void n(T);",
    "template <std/**/::integral T> void o(T);",
    "template <std /* a */ :: /* b */ integral T> void p(T);",
    "template <std\\\n::integral T> void q(T);",
    "template <st\\\nd::integral T> void r(T);",
    "template <class T,",
    "          class U>",
    "#if 0",
    "#endif",
    "#ifdef __cplusplus",
    "namespace x {",
    "}",
    'const char *s = "concept auto";',
    "",
]


def _mixes() -> list[list[list[str]]]:
    """Each line as a header of its own, then random sets of three headers."""
    rng = random.Random(0)
    return [[[line]] for line in _LINES] + [
        [rng.choices(_LINES, k=rng.randint(1, 9)) for _ in range(3)] for _ in range(150)
    ]


@pytest.mark.parametrize("headers", _mixes())
def test_the_prefilter_changes_no_result(tmp_path, monkeypatch, headers):
    """Oracle: the same scan reading every file and line."""
    paths = []
    for i, lines in enumerate(headers):
        path = tmp_path / f"h{i}.hpp"
        path.write_text("\n".join(lines) + "\n")
        paths.append(path)
    for memo in (cpp20._SCAN_MEMO, cpp20._SHADOW_MEMO):
        monkeypatch.setattr(memo, "get_or_compute", lambda _key, run: run())
    scan = cpp20._find_cpp20_requirements
    scan = getattr(scan, "__wrapped__", scan)
    for decision in (False, True):
        filtered = scan(paths, for_language_mode_decision=decision)
        with monkeypatch.context() as patch:
            patch.setattr(cpp20, "_may_spell_cpp20", lambda _text: True)
            assert filtered == scan(paths, for_language_mode_decision=decision)


def test_a_plain_c_header_is_not_prepared(tmp_path, monkeypatch):
    header = tmp_path / "c.h"
    header.write_text("int f(int);\n" * 5)
    monkeypatch.setattr(cpp20, "_prepare_content", None)  # any call would raise
    assert not cpp20._find_cpp20_requirements([header])
