# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Parse a castxml XML document with its repeated attribute values shared.

castxml output is dominated by reference attributes whose values repeat
across hundreds of thousands of elements (``file="f1"``, ``context="_1"``,
type ids, ``extern="1"``): a 26 MB ``libmkl_rt`` header dump carries 1.5M
attribute values but only 193k distinct ones. ElementTree allocates a fresh
string for each, so the parsed tree was ~170 MiB per side and the single
largest allocation site of a large compare. Sharing equal values cuts it by
about a third; the pool lives only for the parse.

``Argument`` elements are the bulk of what is left: on the same dump they
are 256k of 285k elements, and every one is a distinct object carrying its
own ``file``/``line``/``location``. Readers only consult the semantic
attributes in :data:`ARGUMENT_ATTRIBUTES_READ`, including native adjusted
types and explicit object parameter metadata. With only those kept, the same
parameter spelling recurs across thousands of signatures. So each
``Argument`` is reduced to those attributes and, as its parent closes,
replaced by one shared element per distinct attribute set; the fresh copy is
freed immediately, which lowers both peak and resident memory
(116 -> 26 MiB live on that dump). Sharing is sound because readers leave
shared nodes untouched. ``tests/test_castxml_xml_argument_interning.py``
pins both halves of that claim against the parser's own source.

Parsing still goes through defusedxml's parser, so its entity/DTD
protections are unchanged; only the tree builder differs.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast
from xml.etree.ElementTree import Element, TreeBuilder

from defusedxml.ElementTree import DefusedXMLParser, parse as _defused_parse

from .ast_cache_location import AST_DISK_CACHE

if TYPE_CHECKING:
    from .tu_parse_store import TuParseStore

__all__ = [
    "ARGUMENT_ATTRIBUTES_READ",
    "parse_castxml_text",
    "parse_castxml_xml",
    "read_cached_castxml",
]

#: The only ``Argument`` attributes any castxml reader consults
#: (``extract.headers.castxml.functions.parse_function_params`` and
#: ``type_resolution.param_is_va_list``). Adding a reader of another one
#: means adding it here, or it reads ``None``.
ARGUMENT_ATTRIBUTES_READ: frozenset[str] = frozenset(
    {
        "name",
        "type",
        "default",
        "original_type",
        "adjusted_type",
        "explicit_object",
        "type_spelling",
        "parameter_depth",
        "parameter_index",
    }
)


class _SharingTreeBuilder(TreeBuilder):
    """A :class:`TreeBuilder` that stores one object per distinct attribute
    value, and one ``Argument`` element per distinct parameter spelling."""

    def __init__(self) -> None:
        super().__init__()
        self._pool: dict[str, str] = {}
        self._arguments: dict[tuple[object, ...], Element] = {}

    def start(
        self, tag: str | Callable[..., Element], attrs: dict[str, str]
    ) -> Element:
        pool = self._pool
        if tag == "Argument":
            attrs = {k: v for k, v in attrs.items() if k in ARGUMENT_ATTRIBUTES_READ}
        return super().start(tag, {k: pool.setdefault(v, v) for k, v in attrs.items()})

    def end(self, tag: str | Callable[..., Element]) -> Element:
        # Same tag type `start` takes (an element factory is a valid tag).
        el = super().end(cast(str, tag))
        if len(el):
            shared = self._arguments
            for i, child in enumerate(el):
                # A childless Argument is fully described by its attributes
                # and its text/tail.
                if child.tag == "Argument" and not len(child):
                    key = (child.text, child.tail, *sorted(child.attrib.items()))
                    el[i] = shared.setdefault(key, child)
        return el


def parse_castxml_xml(path: Path | str) -> Element:
    """The root element of the castxml document at *path*.

    Raises whatever the defused parser raises for malformed or unsafe input,
    exactly like ``defusedxml.ElementTree.parse(path).getroot()``.
    """
    parser = DefusedXMLParser(target=_SharingTreeBuilder())
    return cast(Element, _defused_parse(str(path), parser=parser).getroot())


def parse_castxml_text(text: str) -> Element:
    """The root element of the castxml document held in *text*.

    The same defused parser and tree builder as :func:`parse_castxml_xml`, so a
    tree parsed from a stored payload is the tree the cold run parsed from disk.
    """
    parser = DefusedXMLParser(target=_SharingTreeBuilder())
    parser.feed(text)
    return cast(Element, parser.close())


def read_cached_castxml(
    store: TuParseStore, key: str, parse: Callable[[str], Element]
) -> Element | None:
    """The parsed castxml tree stored under *key*, or ``None`` on a miss.

    A payload the parser rejects is a miss, never an error: the caller re-runs
    castxml, and the fresh publish replaces the unusable entry.
    """
    payload = store.lookup(key)
    if payload is None:
        return None
    try:
        root = parse(payload)
    except Exception:
        store.evict(key)
        AST_DISK_CACHE.record(hit=False)
        return None
    AST_DISK_CACHE.record(hit=True)
    return root
