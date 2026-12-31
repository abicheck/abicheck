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
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from itertools import combinations
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..._compiler_options import split_gcc_options
from ...header_conditionals import expand_collector_headers
from ...header_utils import include_operand_dirs
from ...model.guarded_layout import (
    LAYOUT,
    SCAN,
    LayoutScan,
    is_processor_macro,
    layout_change,
    layout_keys,
    open_macros,
    other_way_round,
    setting_of,
)
from ..extraction_limitations import add_snapshot_limitation
from .layout_prober import Containers, Prober, Replies
from .record_heads import PARENS

if TYPE_CHECKING:
    from ...compile_context import CompileContext
    from ...model import AbiSnapshot

__all__ = [
    "LAYOUT",
    "KnownLayouts",
    "attach_guarded_layouts",
    "attach_unit_layouts",
    "guarded_layouts",
]

#: Each costs one more run of the header compiler.
_MOST_MACROS = 8
#: Headers to read when following ``#include``, those given aside.
_MOST_HEADERS = 400
_UNMEASURED = (
    "the sources of this library disagree on options its headers test, and the "
    "layouts under some of them could not be measured"
)

_COMMENT = re.compile(
    r"/\*.*?\*/|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])'", re.DOTALL
)
_DIRECTIVE = re.compile(r"[ \t]*#[ \t]*(\w+)(.*)")
_INCLUDE = re.compile(
    r"^[ \t]*#[ \t]*include[ \t]*([<\"])([^>\"\n]+)[>\"]", re.MULTILINE
)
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
        self.included = _INCLUDE.findall(source)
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
    return _guarded([_Header(source) for source in sources])


def _guarded(headers: Sequence[_Header]) -> dict[str, list[str]]:
    tests: dict[str, set[str]] = {}
    definitions: dict[str, int] = {}
    aligns: set[str] = set()
    bodies: dict[str, set[str]] = {}
    for name, body, tested in (d for header in headers for d in header.defines):
        tests.setdefault(name, set()).update(tested)
        definitions[name] = definitions.get(name, 0) + 1
        bodies.setdefault(name, set()).update(_WORD.findall(body))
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
        words |= set(_WORD.findall(declaration)) & aligns
        left = list(words & bodies.keys())
        while left:  # ``#define LEN N`` varies with ``N``.
            more = bodies[left.pop()] - words
            words |= more
            left += more & bodies.keys()
        return words & varies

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


def _defaults(headers: Iterable[_Header]) -> dict[str, str]:
    """Macros that ``#ifndef N`` / ``#define N 0`` gives a value, and the value.

    Empty when the headers have more than one.
    """
    found: dict[str, str] = {}
    for name, body, tested in (d for header in headers for d in header.defines):
        if name in tested:
            found[name] = "" if found.get(name, body) != body else body
    return {name: body.strip() for name, body in found.items()}


class _Project:
    """The given headers and those of the same project that they include."""

    def __init__(
        self,
        headers: Iterable[Path],
        includes: Sequence[Path],
        compile_ctx: CompileContext | None,
    ) -> None:
        if compile_ctx is not None:
            passed = (
                *split_gcc_options(compile_ctx.gcc_options or ""),
                *compile_ctx.gcc_option_tokens,
            )
            includes = [*includes, *include_operand_dirs(passed)]
        #: The given ones that could be read.
        self.given: list[Path] = []
        self.headers: list[_Header] = []
        #: Whether all of it was read.
        self.complete = True
        left = list(expand_collector_headers(headers))
        given, seen = len(left), {path.resolve() for path in left}
        for index, path in enumerate(left):  # Grows in the loop.
            if index >= max(given, _MOST_HEADERS):
                self.complete = False
                break
            try:
                source = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.complete = False
                continue
            if index < given:
                self.given.append(path)
            self.headers.append(_Header(source))
            for quote, name in self.headers[-1].included:
                found = _find(name, path, includes)
                if found is None:
                    # Every folder that the parse was given is searched, so
                    # ``<vector>`` comes from the compiler's own. ``"config.h"``
                    # does not.
                    self.complete = self.complete and quote == "<"
                elif found not in seen:
                    seen.add(found)
                    left.append(found)


def _find(name: str, header: Path, includes: Sequence[Path]) -> Path | None:
    """Where *header* gets *name* from: beside it, above it or from *includes*.

    ``include/lib/a.h`` says ``<lib/b.h>``, and nobody has to pass ``include``.
    """
    for folder in (header.parent, *includes, *list(header.parents)[1:4]):
        path = folder / name
        if path.is_file():
            return path.resolve()
    return None


class KnownLayouts:
    """What :func:`attach_guarded_layouts` read of one header set and its options."""

    def __init__(self) -> None:
        self.replies = Replies()
        self.project: _Project | None = None
        self.guarded: dict[str, list[str]] = {}


def _guarded_records(
    snap: AbiSnapshot, found: Mapping[str, list[str]]
) -> dict[str, list[str]]:
    """Registry name of a record to the macros in the way of its layout.

    *found* is what :func:`_guarded` says of the headers."""
    guarded: dict[str, list[str]] = {}
    for key, record in layout_keys(snap).items():
        # ``ns::Tr<a::T>``: the scope before the arguments goes.
        head, opened, arguments = record.name.replace(" ", "").partition("<")
        template = head.rpartition("::")[2]
        macros = found.get(template + opened + arguments) or found.get(template)
        if macros:
            guarded[key] = macros
    return guarded


def attach_guarded_layouts(
    snap: AbiSnapshot,
    headers: Iterable[Path],
    *,
    includes: Sequence[Path] = (),
    compile_ctx: CompileContext | None = None,
    known: KnownLayouts | None = None,
) -> None:
    """Record what the layouts of the records in *snap* depend on.

    For a header parse without a compile database. Each layout is also measured
    with the macro the other way round, so that a comparison sees both. An entry
    never settles a finding: it is marked ambiguous, which the reconciler leaves
    alone. *known* holds what an earlier call for the same headers read and
    measured, and gets what this one does.
    """
    if not snap.from_headers or snap.conditional_fields:
        return
    known = KnownLayouts() if known is None else known
    if known.project is None:
        known.project = _Project(headers, includes, compile_ctx)
        known.guarded = _guarded(known.project.headers)
    project = known.project
    guarded = _guarded_records(snap, known.guarded)
    for record, macros in guarded.items():
        entry: dict[str, object] = {"guard": " ".join(macros), "ambiguous": True}
        snap.conditional_fields[record] = {LAYOUT: entry}
    # A later release can test a macro that this one does not. That this one was
    # read, and does not, is what makes the two comparable.
    scan: LayoutScan = {
        "complete": project.complete,
        "depends": {},
        "same": {},
        "settings": {},
    }
    looked: dict[str, object] = {"guard": "", "ambiguous": True, "scan": scan}
    macros = sorted(open_macros(snap))[:_MOST_MACROS]
    snap.conditional_fields[SCAN] = {LAYOUT: looked}
    containers = Containers(layout_keys(snap))
    # Those that an option of this parse states too: the other side may not.
    for macro in sorted(set().union(*guarded.values())):
        around = containers.around(r for r, found in guarded.items() if macro in found)
        scan["depends"][macro] = sorted(around)
    if not macros:
        return
    names = set().union(*(scan["depends"][macro] for macro in macros))
    prober = Prober(
        *(snap, project.given, includes, compile_ctx, names, macros),
        replies=known.replies,
    )
    (plain,) = prober.measure([()])
    if not plain:
        return
    defaults = _defaults(project.headers)
    turned = {
        macro: other_way_round(
            macro, defined=macro in prober.defined, default=defaults.get(macro)
        )
        for macro in macros
        # A processor macro that is on belongs to the baseline of the target.
        if macro not in prober.defined or not is_processor_macro(macro)
    }
    left = [macro for macro, options in turned.items() if options]
    for macro in left:
        here = setting_of(
            macro, defined=macro in prober.defined, default=defaults.get(macro)
        )
        scan["settings"][macro] = [here, " ".join(turned[macro])]
    for macro, layouts in zip(left, prober.measure([turned[m] for m in left])):
        for record in sorted(plain.keys() & layouts.keys()):
            if not layout_change(plain[record], layouts[record]):
                scan["same"].setdefault(macro, []).append(record)
                continue
            measured = _entry(snap, record, macro)
            measured.setdefault("layouts", {})[macro] = layouts[record]
            measured["plain"] = {"": plain[record]}


def _entry(snap: AbiSnapshot, record: str, macro: str = "") -> dict[str, Any]:
    """The entry of *record*, new for one that only holds a guarded record."""
    fields = snap.conditional_fields.setdefault(record, {})
    entry = fields.setdefault(LAYOUT, {"guard": macro, "ambiguous": True})
    guards = str(entry["guard"]).split()
    if macro and macro not in guards:
        entry["guard"] = " ".join(sorted([*guards, macro]))
    return entry


def _sources_compared(snap: AbiSnapshot) -> None:
    """Note that a record without per-source layouts has one in every source."""
    looked = snap.conditional_fields.setdefault(SCAN, {})
    looked.setdefault(LAYOUT, {"guard": "", "ambiguous": True})["sources"] = True


def attach_unit_layouts(
    snap: AbiSnapshot,
    headers: Iterable[Path],
    *,
    includes: Sequence[Path] = (),
    compile_ctx: CompileContext | None = None,
    folded: bool = False,
) -> None:
    """Record each type that the sources behind these headers lay out differently.

    They were built with options that the headers test, and a parse has room for
    one set of them. *folded* says that the build data has sources with these
    headers, so that no options to tell apart means sources that agree.
    """
    if not snap.from_headers:
        return
    if compile_ctx is None or compile_ctx.unit_options is None:
        if folded:
            _sources_compared(snap)
        return
    parsed, units = compile_ctx.unit_options
    project = _Project(headers, includes, compile_ctx)
    # Every record: ``alignas(__BIGGEST_ALIGNMENT__)`` has no condition around it.
    records = layout_keys(snap)
    first = Containers(records).around(
        _guarded_records(snap, _guarded(project.headers))
    )
    # An include guard is the same for every source, and costs a line.
    tested = sorted(
        {m for h in project.headers for at in h.tests for g in at for m in g}
    )
    prober = Prober(
        *(snap, project.given, includes, compile_ctx, set(records), tested),
        first=first,
    )
    measured = dict(zip(units, prober.measure(units, without=parsed)))
    if prober.left_out or (prober.asks and not all(measured.values())):
        add_snapshot_limitation(snap, _UNMEASURED)
    else:
        _sources_compared(snap)
    defined = list(prober.defined_with.values())
    if apart := set().union(*defined) - set(tested).intersection(*defined):
        shown = ", ".join(sorted(apart)[:_MOST_MACROS])
        add_snapshot_limitation(
            snap,
            f"the headers test {shown}, which only some of the sources define: across "
            "the sources, sizes, alignments and member offsets are compared, and "
            "other declarations are not",
        )
    for record in sorted(set().union(*measured.values())):
        layouts = {
            " ".join(options) or "none of these options": found[record]
            for options, found in measured.items()
            if record in found
        }
        if any(layout_change(a, b) for a, b in combinations(layouts.values(), 2)):
            _entry(snap, record)["units"] = layouts
