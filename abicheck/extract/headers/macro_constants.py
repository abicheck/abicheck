# SPDX-License-Identifier: Apache-2.0
"""Observe the active macros of the installed headers a run was given.

The preprocessing stream supplies activity and ownership. Do not promote an
include guard or a command line definition into the public source contract.
A name with a leading underscore is reserved or internal, and one that a header
this one includes defines belongs there. A public macro can expand through both,
so they are recorded under another key. A definition that was not recorded still
blocks an inference of removal.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Collection, Sequence
from pathlib import Path
from xml.etree.ElementTree import Element

from ...model.macro_definitions import encode
from ...model.public_macro_values import (
    ALL_NAMES,
    ENVIRONMENT_KEY,
    GUARD_VALUE,
    HEADER_KEY,
    INCLUDED_MACRO_PREFIX,
    NAMES_KEY,
    PRODUCER_KEY,
    RESERVED_MACRO_PREFIX,
    SELF_VALUE,
    SEVERAL_HEADERS,
    SYSTEM_KEY,
    UNMODELLED_VALUE,
)
from ...model.vocabulary import ScopeOrigin
from ..declaration_provenance import classify_origin, is_system_header
from .header_files import file_includes, header_entries

MACRO_TABLE = "_abicheck_integer_macros"
_MARKER = re.compile(r'^#\s*(?:line\s+)?\d+\s+"((?:\\.|[^"\\])*)"')
_DIRECTIVE = re.compile(r"^#(define|undef)\s+([A-Za-z_]\w*)(.*)$")
_NAME = re.compile(r"[A-Za-z]\w*")
_GUARD_NAME = re.compile(r"(?i)\w*_(?:H|HH|HPP|HXX|INC|INL|INCLUDED|GUARD)_*")
_GUARD = re.compile(
    r"(?m)^[ \t]*#\s*(?:ifndef\s+|if\s*!\s*defined\s*\(?\s*)([A-Za-z_]\w*)"
)
_COMMENT = re.compile(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*', re.DOTALL)
_OPENING = re.compile(
    r"#\s*(?:ifndef\s+(\w+)|if\s*!\s*defined\s*(?:\(\s*(\w+)\s*\)|(\w+)))"
)
#: Of the macros of included headers past this many, only those a public one
#: expands through are recorded; of the others, that they are defined.
_MAX_INCLUDED = 4096
#: Past this many they are part of the environment.
_MAX_NAMED = 32768
_WORD = re.compile(r"[A-Za-z_]\w*")
_INTEGER = re.compile(r"0[xX][a-fA-F0-9]+|0[0-7]*|[1-9][0-9]*")


def _value(tail: str) -> str:
    """The entry of ``#define NAME<tail>``: decimal digits for a small plain
    integer, however it is written, and the definition for everything else."""
    value = tail.strip() if tail[:1].isspace() else ""
    while value.startswith("(") and value.endswith(")"):
        value = value[1:-1].strip()
    if _INTEGER.fullmatch(value) and len(value) <= 16:
        number = int(value, 8 if value.startswith("0") and value.isdigit() else 0)
        if number <= 32767:
            return str(number)
    return encode(tail)


def _context_value(tail: str) -> str:
    """The entry of a macro that is only expanded through. One too long to record
    is a name of its text, so that a change of it still shows."""
    value = _value(tail)
    if value != UNMODELLED_VALUE:
        return value
    return f"=unrecorded_{hashlib.sha256(tail.encode()).hexdigest()[:16]}"


def _text_digest(path: str) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return "?"


def _only_used(
    table: dict[str, str], included: dict[str, tuple[str, str]]
) -> dict[str, tuple[str, str]]:
    used: set[str] = set()
    todo = [word for text in table.values() for word in _WORD.findall(text)]
    while todo:
        name = todo.pop()
        if name in included and name not in used:
            used.add(name)
            todo += _WORD.findall(included[name][1])
    return {
        name: (prefix, text if name in used else "=unrecorded")
        for name, (prefix, text) in included.items()
    }


def _include_guard(source: str) -> str | None:
    """The name whose ``#ifndef`` spans the whole header, not only a default."""
    text = _COMMENT.sub(
        lambda m: m[0] if m[0][0] == '"' else " ", source.replace("\\\n", "")
    )
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    while lines and re.fullmatch(r"#\s*pragma\s+once", lines[0]):
        del lines[0]
    opening = _OPENING.fullmatch(lines[0]) if lines else None
    if opening is None:
        return None
    depth = 0
    for at, line in enumerate(lines):
        directive = re.match(r"#\s*(if|endif|el)", line)
        if directive is None:
            continue
        if directive[1] == "el":
            if depth == 1:
                return None
            continue
        depth += 1 if directive[1] == "if" else -1
        if depth == 0:
            # Between the test and its end: the definition and a body.
            spans = at == len(lines) - 1 and at > 2
            return next(filter(None, opening.groups())) if spans else None
    return None


def _entry(name: str, tail: str, guards: set[str], include_guard: str | None) -> str:
    if tail.split() == [name]:
        return SELF_VALUE
    # ``#ifndef OPT_A`` before a default value of ``OPT_A``, or before an empty
    # one that a client tests, is no header guard: the test of one spans the
    # header.
    if name == include_guard and tail.strip() in ("", "1"):
        return GUARD_VALUE
    # One whose test does not span the header is told by its name alone.
    if name in guards and tail.strip() in ("", "1") and _GUARD_NAME.fullmatch(name):
        return UNMODELLED_VALUE if tail.strip() else GUARD_VALUE
    return _value(tail)


class _Source:
    """What the text of one public header adds to the preprocessed stream."""

    def __init__(self, header: Path) -> None:
        self.text = header.read_text(encoding="utf-8")
        self.moves_lines = bool(
            re.search(r"(?m)^[ \t]*#\s*(?:line\b|[0-9])", self.text)
        )
        #: A definition here may be popped, or be the text of a raw string.
        self.unread = any(t in self.text for t in ("push_macro", "pop_macro", 'R"'))
        self.guards = set(_GUARD.findall(self.text))
        self.include_guard = _include_guard(self.text)


def _sources(headers: Sequence[Path]) -> dict[str, _Source] | None:
    """The given headers by path; None when the stream cannot be read by one."""
    try:
        found = {
            os.path.normpath(path): _Source(path)
            for path in (header.resolve() for header in headers)
        }
    except (OSError, UnicodeError):
        return None
    if not found or any(s.moves_lines for s in found.values()):
        return None
    if len(found) == 1 and next(iter(found.values())).unread:
        return None
    return found


class _Stream:
    """The files a preprocessed stream is in, from its line markers."""

    def __init__(self, own: Collection[str]) -> None:
        self.own = own
        self.stack: list[str] = []
        self.system = False
        self.entered: set[str] = set()
        #: The system headers entered from a public one.
        self.system_files: set[str] = set()
        #: Every file of the tree, not of the system, the stream entered.
        self.reached: list[str] = []

    def marker(self, path: str, flags: list[str]) -> None:
        self.system = "3" in flags or path.startswith("<")
        if "1" in flags:
            self.stack.append(path)
            if path in self.own:
                self.entered.add(path)
            if path.startswith("<"):
                return
            if self.system or is_system_header(path):
                if self.inside:
                    self.system_files.add(path)
            else:
                self.reached.append(path)
        elif "2" in flags and self.stack:
            self.stack.pop()

    @property
    def current(self) -> str:
        return self.stack[-1] if self.stack else ""

    @property
    def inside(self) -> bool:
        """In a public header, or in what one includes."""
        return any(path in self.own for path in self.stack)


def observe(text: str, *headers: Path) -> str | None:
    """The macros and the files of *headers*, read from the stream that includes
    them in turn. An empty inventory is an answer; None is none."""
    sources = _sources(headers)
    if sources is None or "\ufffd" in text:
        return None
    stream = _Stream(sources)
    table: dict[str, str] = {}
    included: dict[str, tuple[str, str]] = {}
    external = hashlib.sha256()
    for line in text.splitlines():
        if not line.startswith("#"):
            continue
        if marker := _MARKER.match(line):
            path = os.path.normpath(re.sub(r"\\(.)", r"\1", marker[1]))
            stream.marker(path, line[marker.end() :].split())
            continue
        match = _DIRECTIVE.fullmatch(line)
        if not match:
            continue
        op, name, tail = match.groups()
        source = sources.get(stream.current)
        table.pop(name, None)
        included.pop(name, None)
        if source is None and not stream.inside:
            # Different predefines or command-line options can explain an
            # apparent disappearance.
            external.update((line + "\n").encode())
        elif source is None and (stream.system or is_system_header(stream.current)):
            continue
        elif op == "define":
            public = _NAME.fullmatch(name)
            if source is not None and public and not source.unread:
                table[name] = _entry(name, tail, source.guards, source.include_guard)
            else:
                prefix = INCLUDED_MACRO_PREFIX if public else RESERVED_MACRO_PREFIX
                included[name] = prefix, _context_value(tail)
    # Every header was entered, by itself or through another, and was left.
    if stream.entered != set(sources) or stream.inside:
        return None
    if len(included) > _MAX_NAMED:
        external.update(json.dumps(included, sort_keys=True).encode())
        included = {}
    elif len(included) > _MAX_INCLUDED:
        included = _only_used(table, included)
    table.update((prefix + n, v) for n, (prefix, v) in included.items())
    table[ENVIRONMENT_KEY] = external.hexdigest()
    table[NAMES_KEY] = ALL_NAMES
    table[SYSTEM_KEY] = "\n".join(
        f"{path} {_text_digest(path)}" for path in sorted(stream.system_files)
    )
    table["@paths"] = json.dumps(sorted(sources))
    table["@files"] = json.dumps(file_includes(stream.reached, sources))
    return json.dumps(table, sort_keys=True)


def public_macro_constants(parser: object, producer: str) -> dict[str, str] | None:
    if not getattr(parser, "_have_public_set", False):
        return None
    root = getattr(parser, "_root", None)
    if isinstance(root, Element):
        root = root.find("AbicheckPreprocessed")
    if not isinstance(root, (dict, Element)):
        return None
    payload = root.get(MACRO_TABLE)
    if not isinstance(payload, str):
        return None
    try:
        table = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(table, dict) or not all(
        isinstance(v, str) for v in table.values()
    ):
        return None
    paths = json.loads(table.pop("@paths", "[]"))
    files = json.loads(table.pop("@files", "{}"))
    segs = getattr(parser, "_pub_header_segs", [])
    dirs = getattr(parser, "_pub_dir_segs", [])

    def is_public(path: str) -> bool:
        origin = classify_origin(path, segs, dirs, have_public_set=True)
        return origin == ScopeOrigin.PUBLIC_HEADER

    if not paths or not all(map(is_public, paths)):
        return None
    public = {path: found for path, found in files.items() if is_public(path)}
    table.update(header_entries(public, dirs))
    table[HEADER_KEY] = Path(paths[0]).name if len(paths) == 1 else SEVERAL_HEADERS
    table[PRODUCER_KEY] = producer
    return table
