# SPDX-License-Identifier: Apache-2.0
"""CastXML names an enum by its typedef; the source tells whether it has a tag."""

from __future__ import annotations

from xml.etree.ElementTree import fromstring

import pytest

from abicheck.extract.headers.castxml.typedef_attributes import (
    NO_TAG,
    UNREAD,
    read_marks,
)

_DOCUMENT = """<GCC_XML><File id="f1" name="a.h"/>
<Enumeration id="_1" name="T" file="f1" line="1"/>
<ElaboratedType id="_2" type="_1"/>
<Typedef id="_3" name="T" type="_2" file="f1" line="{line}"/></GCC_XML>"""


@pytest.mark.parametrize(
    ("text", "mark"),
    [
        ("typedef enum { A } T;", NO_TAG),
        ("typedef enum\n{\n A\n}\nT;", NO_TAG),
        ("typedef enum { A } T, *P;", NO_TAG),
        ("typedef enum { A } *P, T;", NO_TAG),
        ("typedef enum : int { A } T;", NO_TAG),
        ("typedef enum __attribute__((packed)) { A } T;", NO_TAG),
        ("typedef enum { A } T __attribute__((aligned(8)));", NO_TAG),
        ("typedef enum T { A } T;", None),
        ("typedef enum T\n{\n A\n}\nT;", None),
        ("typedef enum T { A } *P, T;", None),
        ("typedef enum T : int { A } T;", None),
        ("typedef enum __attribute__((packed)) T { A } T;", None),
        ("enum T { A }; typedef enum T T;", None),
        ("int unrelated;", UNREAD),
    ],
)
def test_an_enum_has_the_tag_its_source_gives_it(text, mark) -> None:
    lines = dict(enumerate(text.split("\n"), 1))
    root = fromstring(_DOCUMENT.format(line=len(lines)))
    marks = read_marks(root, {"a.h": lines}, str)
    assert marks.get("_1") == mark
