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
"""The castxml header backend's explicit-specialization evidence
(``Function.explicit_instantiation_fact``).

Template-enabled XML records the instantiation kind directly. With older
producers only an explicit specialization can be proven from the location
and the source text of its declarator.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from xml.etree.ElementTree import Element

from ....model.explicit_instantiation import ExplicitInstantiation
from ....model.fact import Fact
from .calling_convention import _ctx_code_window
from .context import CastxmlParserContext

#: ``template <>`` (a specialization's introducer; the closing ``>`` may sit
#: on the same line only).
_SPECIALIZATION_RE = re.compile(r"\btemplate\s*<\s*>")


def castxml_explicit_instantiation_fact(
    ctx: CastxmlParserContext, el: Element
) -> Fact[ExplicitInstantiation] | None:
    """Read the producer's kind, falling back to source for legacy XML."""
    kind = el.get("instantiation")
    if kind is not None:
        value = {
            "explicit-declaration": ExplicitInstantiation.DECLARATION,
            "explicit-definition": ExplicitInstantiation.DEFINITION,
            "explicit-specialization": ExplicitInstantiation.SPECIALIZATION,
            "implicit": ExplicitInstantiation.ABSENT,
        }.get(kind)
        return Fact.present(value, producer="castxml") if value is not None else None
    name = el.get("name", "")
    decl = _raw_declaration_lines(ctx, el)
    if decl is None or not name:
        return None
    lines, line_no = decl
    code, start, end = _ctx_code_window(ctx, lines, line_no)
    if not _declares_specialization(code, start, end, name):
        return None
    return Fact.present(ExplicitInstantiation.SPECIALIZATION, producer="castxml")


def _raw_declaration_lines(
    ctx: CastxmlParserContext, el: Element
) -> tuple[list[str], int] | None:
    """The original header's lines and the element's 1-based line.

    Read raw, not through the preprocessed table: that table keeps lines only
    for declarations that spell a calling convention, so it cannot answer for
    a specialization that spells none.
    """
    file_el = ctx.id_map.get(el.get("file", ""))
    line_raw = el.get("line", "")
    fname = file_el.get("name", "") if file_el is not None else ""
    if not fname or not line_raw.isdigit():
        return None
    lines = ctx.source_lines_cache.get(fname)
    if lines is None:
        try:
            lines = Path(fname).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return None
        ctx.source_lines_cache[fname] = lines
    line_no = int(line_raw)
    return (lines, line_no) if 1 <= line_no <= len(lines) else None


#: Characters an operator symbol is made of.
_OPERATOR_CHARS = frozenset("+-*/%^&|~!=<>,()[]")
#: Characters that would extend a symbol, so ``operator+=`` is not ``operator+``.
#: ``(`` opens the parameter list and does not extend it.
_EXTENDING_CHARS = frozenset("+-*/%^&|~!=<>")


def _is_word(ch: str) -> bool:
    return ch == "_" or ch.isalnum()


def _declarator_starts(text: str, start: int, name: str) -> Iterator[int]:
    """Offsets from *start* where the declarator *name* begins in *text*.

    An identifier must be a whole word. An operator symbol (castxml names it
    bare, ``+``) must follow the ``operator`` keyword, optional spaces between,
    and not run into another operator character.
    """
    if name and _is_word(name[0]):
        pos = text.find(name, start)
        while pos != -1:
            end = pos + len(name)
            before = text[pos - 1] if pos > 0 else ""
            after = text[end] if end < len(text) else ""
            if not (before and _is_word(before)) and not (after and _is_word(after)):
                yield pos
            pos = text.find(name, pos + 1)
        return
    if not name or any(ch not in _OPERATOR_CHARS for ch in name):
        return
    pos = text.find("operator", start)
    while pos != -1:
        j = pos + len("operator")
        while j < len(text) and text[j] in " \t":
            j += 1
        end = j + len(name)
        after = text[end] if end < len(text) else ""
        if text.startswith(name, j) and not (after and after in _EXTENDING_CHARS):
            yield pos
        pos = text.find("operator", pos + 1)


def _declares_specialization(code: str, start: int, end: int, name: str) -> bool:
    """Whether a ``template <>`` introduces the declarator *name* on the
    reported line (or the wrapped line above it).

    Each whole-word occurrence (or ``operator`` form) of *name* on the reported
    line is checked on its own, so a same-line primary-template namesake does
    not hide a later specialization. Between the introducer and the declarator
    there must be no ``;``, ``{`` or ``}``: that rules out an earlier
    declaration's end, and a class specialization's body, whose members get
    no introducer of their own.
    """
    prefix = code[:end]
    for at in _declarator_starts(prefix, start, name):
        for introducer in _SPECIALIZATION_RE.finditer(prefix[:at]):
            between = prefix[introducer.end() : at]
            if not any(ch in between for ch in ";{}"):
                return True
    return False
