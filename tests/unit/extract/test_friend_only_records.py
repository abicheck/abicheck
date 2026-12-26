# SPDX-License-Identifier: Apache-2.0
"""A class that only ``friend class C;`` names is no declaration for a caller.

[namespace.memdef]/3: the name is not found by lookup until a declaration of
its own is seen. The documents are what CastXML 0.8 writes for the C++ in each
row; the answer is whether a caller of that header can write ``C *p;``.
"""

from __future__ import annotations

from xml.etree import ElementTree

import pytest

from abicheck.extract.headers.castxml.context import CastxmlParserContext
from abicheck.extract.headers.castxml.friend_only_records import friend_only_records

_P = '<Class id="_2" name="P" context="_1" file="f1" line="1" befriending="_4"/>'
_C = '<Class id="_3" name="C" context="_1" file="f1" line="1" %s/>'
_KEYWORD = '<ElaboratedType id="_4" keyword="class" type="_3"/>'
_INCOMPLETE = _C % 'incomplete="1"'


@pytest.mark.parametrize(
    ("members", "elements", "nameable"),
    [
        # class P { friend class C; };
        ("_2", [_P, _INCOMPLETE, _KEYWORD], False),
        ("_2", [_P.replace("_4", "_3"), _INCOMPLETE], False),
        # class C; class P { friend class C; };
        ("_3 _2", [_P, _INCOMPLETE, _KEYWORD], True),
        # class P { friend class C; }; int g(class C *);
        (
            "_2 _5",
            [
                _P,
                _INCOMPLETE,
                _KEYWORD,
                '<PointerType id="_6" type="_4"/>',
                '<Function id="_5" name="g"><Argument type="_6"/></Function>',
            ],
            True,
        ),
        # class P { friend class C; }; class C {};
        ("_2 _3", [_P, _C % 'size="8"', _KEYWORD], True),
        # A document that does not list the namespace's members proves nothing.
        (None, [_P, _INCOMPLETE, _KEYWORD], True),
    ],
)
def test_a_friend_declaration_does_not_declare_its_class(members, elements, nameable):
    listed = f'members="{members}"' if members else ""
    root = ElementTree.fromstring(
        f'<CastXML><Namespace id="_1" name="::" {listed}/>{"".join(elements)}'
        '<File id="f1" name="/w/a.h"/></CastXML>'
    )
    context = CastxmlParserContext(root, set(), set())
    context.build_id_map()
    assert ("_3" not in friend_only_records(context)) is nameable
