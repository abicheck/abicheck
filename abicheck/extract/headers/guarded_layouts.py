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
"""Public records whose layout depends on a macro nobody stated.

``#ifdef __AVX512F__`` around a field, or around the ``alignas`` or the array size
a record uses, gives the record another layout in a build with ``-mavx512f``.
Without build data the headers are parsed with the parser's own macros, and the
parse does not know that there was a choice. This text scan writes the choice down
in :attr:`~abicheck.model.snapshot.AbiSnapshot.conditional_fields`, so that the
comparison can say what it did not verify.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from ...header_conditionals import expand_collector_headers
from .record_heads import PARENS

if TYPE_CHECKING:
    from ...model import AbiSnapshot

__all__ = ["LAYOUT", "attach_guarded_layouts", "guarded_layouts"]

#: The registry key for a record's layout as a whole. No field can have this name.
LAYOUT = "<layout>"

_COMMENT = re.compile(
    r"/\*.*?\*/|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])'", re.DOTALL
)
_DIRECTIVE = re.compile(r"[ \t]*#[ \t]*(\w+)(.*)")
_DEFINED_NAME = re.compile(r"[ \t]*(\w+)(?!\()(.*)")
_WORD = re.compile(r"[A-Za-z_]\w*")
_TESTED = re.compile(r"(?<!\w)[A-Za-z_]\w*")
_OPERATORS = frozenset({"defined", "and", "or", "not", "true", "false"})
_RECORD = re.compile(
    rf"\b(?:struct|class|union)\b((?:[^;{{}}()]|{PARENS})*)\{{", re.DOTALL
)
_KEYWORD = re.compile(r"\b(?:struct|class|union)\b")
_BASES = re.compile(r"(?<!:):(?!:)")
_NAME = re.compile(r"([A-Za-z_]\w*)\s*(<.*>)?$", re.DOTALL)
_BRACE = re.compile(r"[{}]")
_PIECE = re.compile(r"[{};]|[^{};\n]+")
_ALIGNED = re.compile(rf"\b(?:alignas|_Alignas|aligned|__aligned__)\s*({PARENS})")
_EXTENT = re.compile(r"(?<!\[)\[([^\[\]]*)\](?!\])")  # Not ``[[attribute]]``.
#: Parts of a declaration whose parentheses belong to no function.
_ATTRIBUTE = re.compile(
    rf"\b(?:alignas|_Alignas|__attribute__|__attribute|__declspec|decltype)\s*{PARENS}"
)
_TEMPLATE_HEAD = re.compile(r"^\s*template\s*(?=<)")
_ARGUMENTS = re.compile(r"<[^<>]*>")
_ACCESS = re.compile(r"\s*(?:public|private|protected)(?:\s+\w+)?\s*:(?!:)")
#: ``Q_OBJECT`` alone on a line is no part of the next declaration.
_BARE_MACRO = re.compile(rf"\s*[A-Z_][A-Z0-9_]*\s*(?:{PARENS})?\s*$")
_NESTED = re.compile(r"\s*(?:(?:typedef|const|volatile|mutable|static)\s+)*(\w+)\b")
_NO_DATA = re.compile(
    r"\s*(?:static|using|typedef|friend|enum|template|constexpr|inline)\b"
)


def _plain(declaration: str) -> str:
    """*declaration* without attributes and template arguments."""
    text = _ATTRIBUTE.sub("", declaration)
    for _ in range(4):
        text = _ARGUMENTS.sub("", text)
    return text


def _is_function(plain: str) -> bool:
    """Whether the first parentheses are parameters and not ``(*name)``."""
    before, opened, after = plain.partition("(")
    return bool(opened) and "=" not in before and after.lstrip()[:1] not in ("*", "&")


def _moves_bytes(declaration: str) -> bool:
    if re.search(r"\bvirtual\b", declaration):
        return True
    return not _NO_DATA.match(declaration) and not _is_function(_plain(declaration))


class _Body:
    """An open brace inside a record: what it is, and what was read in it."""

    def __init__(self, before: str) -> None:
        plain = _plain(_TEMPLATE_HEAD.sub("", before))
        first = _NESTED.match(plain)
        if first and first[1] == "enum":
            self.kind = "other"
        elif _is_function(plain):
            self.kind = "function"
        elif first and _KEYWORD.fullmatch(first[1]) and "=" not in plain:
            self.kind = "record"
        else:
            self.kind = "other"  # An initializer.
        self.named = len(_WORD.findall(_BASES.split(plain)[0])) > 1
        self.macros: set[str] = set()
        self.clear()

    def clear(self) -> None:
        self.statement = ""
        self.guards: set[str] = set()
        self.inner: _Body | None = None


def _include_guard(lines: list[str]) -> str | None:
    """The macro whose ``#ifndef`` opens with the first condition and closes last.

    ``#ifndef N`` / ``#define N 8`` / ``#endif`` at the top is a default value.
    """
    last = next((line for line in reversed(lines) if line.strip()), "")
    if not _DIRECTIVE.match(last):
        return None
    found = [d.groups() for line in lines if (d := _DIRECTIVE.match(line))]
    # An ``#include`` or a ``#pragma`` may stand before it.
    first = next((i for i, d in enumerate(found) if d[0].startswith("if")), 0)
    found = found[first:]
    if not found:
        return None
    word, rest = found[0]
    if word == "if":
        rest, negated = re.subn(r"^\s*!\s*defined\b", "", rest)
        word = "ifndef" if negated else word
    names = _WORD.findall(rest)
    if word != "ifndef" or len(names) != 1:
        return None
    depth, defined = 0, False
    for index, (directive, rest) in enumerate(found):
        depth += directive in ("if", "ifdef", "ifndef")
        depth -= directive == "endif"
        if depth == 1 and directive == "define":
            defined = defined or _WORD.findall(rest)[:1] == names
        if not depth:
            return names[0] if defined and index == len(found) - 1 else None
    return None


class _Header:
    """One header as text: what is tested where, and what it defines."""

    def __init__(self, source: str) -> None:
        # Blanked in place, so that a line keeps its number.
        text = _COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), source)
        self.text = text = text.replace("\\\n", "  ")
        lines = text.split("\n")
        guard = _include_guard(lines)
        self.starts: list[int] = []
        self.tests: list[tuple[frozenset[str], ...]] = []
        self.directive: list[bool] = []
        self.defines: list[tuple[str, str, frozenset[str]]] = []
        groups: list[frozenset[str]] = []
        position = 0
        for line in lines:
            self.starts.append(position)
            position += len(line) + 1
            found = _DIRECTIVE.match(line)
            self.directive.append(found is not None)
            if found:
                self._track(groups, found.group(1), found.group(2), guard)
            self.tests.append(tuple(groups))

    def _track(
        self, groups: list[frozenset[str]], word: str, rest: str, guard: str | None
    ) -> None:
        if word.startswith("el") and not groups:
            return
        if word in ("if", "ifdef", "ifndef", "elif", "elifdef", "elifndef"):
            rest = re.sub(r"<[\w./+-]+>", "", rest)
            tested = frozenset(_TESTED.findall(rest)) - _OPERATORS - {guard}
            if word.startswith("el"):
                groups[-1] |= tested
            else:
                groups.append(tested)
        elif word == "endif" and groups:
            groups.pop()
        elif word == "define" and (found := _DEFINED_NAME.match(rest)):
            name, body = found.groups()
            self.defines.append((name, body, frozenset().union(*groups)))

    def groups_at(self, position: int) -> tuple[frozenset[str], ...]:
        return self.tests[bisect_right(self.starts, position) - 1]

    def records(self) -> Iterator[tuple[str, str, int, int]]:
        """Each record definition: name, its head, where its body is."""
        for found in _RECORD.finditer(self.text):
            # ``template <class T> struct S``: the last keyword is the record's.
            head = _KEYWORD.split(found.group(1))[-1]
            own = re.sub(r"\s+final\s*$", "", _BASES.split(head)[0].rstrip())
            name = _NAME.search(own)
            depth, end = 1, len(self.text)
            for brace in _BRACE.finditer(self.text, found.end()):
                depth += 1 if brace.group() == "{" else -1
                if not depth:
                    end = brace.start()
                    break
            if name:
                spelled = name[1] + re.sub(r"\s+", "", name[2] or "")
                yield spelled, own[: name.start(1)], found.end(), end
            if re.search(r"\btypedef\s+$", self.text[: found.start()][-40:]):
                after = self.text[end + 1 : end + 200].partition(";")[0]
                alias = _WORD.search(_ATTRIBUTE.sub("", after))
                if alias:
                    yield alias[0], "", found.end(), end

    def layout_macros(
        self, start: int, end: int, used: Callable[[str], set[str]]
    ) -> set[str]:
        """The macros that the bytes of the body between *start* and *end* need."""
        outer = len(self.groups_at(start))
        bodies = [_Body("struct S")]
        line = bisect_right(self.starts, start) - 1
        for piece in _PIECE.finditer(self.text, start, end):
            while (
                line + 1 < len(self.starts) and self.starts[line + 1] <= piece.start()
            ):
                line += 1
            if self.directive[line]:
                continue
            body, text = bodies[-1], piece.group()
            if text == "{":
                bodies.append(_Body(body.statement))
            elif text == "}":
                if len(bodies) > 1:
                    self._close(bodies.pop(), bodies[-1], used)
            elif body.kind != "record":
                continue
            elif text == ";":
                self._declare(body, used)
            else:
                if not body.statement.strip():
                    text = _ACCESS.sub("", text)
                    if _BARE_MACRO.match(text) and self.ends_line(piece.end()):
                        continue
                if text.strip():
                    body.statement += " " + text
                    body.guards.update(*self.tests[line][outer:])
        return bodies[0].macros

    def ends_line(self, position: int) -> bool:
        return self.text[position : position + 1] in ("", "\n")

    @staticmethod
    def _close(closed: _Body, body: _Body, used: Callable[[str], set[str]]) -> None:
        if body.kind != "record":
            return
        if closed.kind == "function":
            if _moves_bytes(body.statement):
                body.macros |= body.guards | used(body.statement)
            body.clear()
        elif closed.kind == "record":
            body.inner = closed
            body.statement = ""

    @staticmethod
    def _declare(body: _Body, used: Callable[[str], set[str]]) -> None:
        inner = body.inner
        if inner is not None:
            # ``struct In { ... };`` alone declares a type and no member.
            if body.statement.strip() or not inner.named:
                body.macros |= body.guards | inner.macros | used(body.statement)
        elif body.statement.strip() and _moves_bytes(body.statement):
            body.macros |= body.guards | used(body.statement)
        body.clear()


def guarded_layouts(sources: Iterable[str]) -> dict[str, list[str]]:
    """Unqualified record name (``Tr<int>``) to the macros its layout depends on.

    The sources are read together: one header often defines the macro that
    another one uses. A macro that the headers define from other macros is
    replaced by those. A macro they only give a default stays, a build can set it.
    """
    headers = [_Header(source) for source in sources]
    tests: dict[str, set[str]] = {}
    definitions: dict[str, int] = {}
    aligns: set[str] = set()
    for name, body, tested in (d for header in headers for d in header.defines):
        tests.setdefault(name, set()).update(tested)
        definitions[name] = definitions.get(name, 0) + 1
        if _ALIGNED.search(body):
            aligns.add(name)
    # A macro with one definition has one value wherever the header compiles.
    varies = {n for n, count in definitions.items() if count > 1 or n in tests[n]}

    def roots(macro: str, seen: frozenset[str] = frozenset()) -> set[str]:
        if macro not in tests or macro in tests[macro]:
            return {macro}
        if macro in seen:
            return set()
        inner = seen | {macro}
        return {root for test in tests[macro] for root in roots(test, inner)}

    def used(declaration: str) -> set[str]:
        """Macros in its alignment and its array sizes."""
        sizes = _ALIGNED.findall(declaration) + _EXTENT.findall(declaration)
        words = {w for size in sizes for w in _WORD.findall(size)}
        return (words | (set(_WORD.findall(declaration)) & aligns)) & varies

    found: dict[str, set[str]] = {}
    for header in headers:
        around: dict[str, list[frozenset[str]]] = {}
        for name, head, start, end in header.records():
            macros = used(head) | header.layout_macros(start, end, used)
            around.setdefault(name, []).append(
                frozenset().union(*header.groups_at(start))
            )
            found.setdefault(name, set()).update(*map(roots, macros))
        for name, outside in around.items():
            if len(outside) > 1:  # One definition in each arm.
                found[name].update(*map(roots, frozenset().union(*outside)))
    return {name: sorted(macros) for name, macros in found.items() if macros}


def attach_guarded_layouts(snap: AbiSnapshot, headers: Iterable[Path]) -> None:
    """Record what the layouts of the records in *snap* depend on.

    For a header parse without a compile database. An entry never settles a
    finding: it is marked ambiguous, which the reconciler leaves alone.
    """
    if not snap.from_headers or snap.conditional_fields:
        return
    sources = []
    for header in expand_collector_headers(headers):
        try:
            sources.append(header.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    found = guarded_layouts(sources)
    for record in snap.declarations.types:
        # ``ns::Tr<a::T>``: the scope before the arguments goes.
        head, opened, arguments = record.name.replace(" ", "").partition("<")
        template = head.rpartition("::")[2]
        macros = found.get(template + opened + arguments) or found.get(template)
        if macros:
            entry: dict[str, object] = {"guard": " ".join(macros), "ambiguous": True}
            snap.conditional_fields[record.name] = {LAYOUT: entry}
