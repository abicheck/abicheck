# SPDX-License-Identifier: Apache-2.0
"""Observe the active macros of a single installed header.

The preprocessing stream supplies activity and ownership. Do not promote an
include guard or a command line definition into the public source contract.
A name with a leading underscore is reserved or internal and is left out. A
definition that was not recorded still blocks an inference of removal.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from xml.etree.ElementTree import Element

from ...model.macro_definitions import encode
from ...model.public_macro_values import (
    ALL_NAMES,
    ENVIRONMENT_KEY,
    GUARD_VALUE,
    HEADER_KEY,
    NAMES_KEY,
    PRODUCER_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
)
from ...model.vocabulary import ScopeOrigin
from ..declaration_provenance import classify_origin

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
    # ``#ifndef OPT_A`` before a default value of ``OPT_A`` is no header guard.
    # A header guard is empty, or it is 1 and its test spans the header.
    if name in guards and (
        not tail.strip() or (name == include_guard and tail.strip() == "1")
    ):
        return GUARD_VALUE
    # One whose test does not span the header is told by its name alone.
    if name in guards and tail.strip() == "1" and _GUARD_NAME.fullmatch(name):
        return UNMODELLED_VALUE
    return _value(tail)


def observe(text: str, header: Path) -> str | None:
    """Keep a scoped observation, including an affirmative empty inventory."""
    try:
        header = header.resolve()
        source = header.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    if (
        any(t in source for t in ("push_macro", "pop_macro", "#line", 'R"'))
        or re.search(r"(?m)^[ \t]*#\s*(?:line\b|[0-9])", source)
        or "\ufffd" in text
    ):
        return None
    guards = set(_GUARD.findall(source))
    include_guard = _include_guard(source)
    path = os.path.normpath(header)
    current = ""
    parent = ""
    returned = False
    table: dict[str, str] = {}
    external = hashlib.sha256()
    for line in text.splitlines():
        if not line.startswith("#"):
            continue
        if marker := _MARKER.match(line):
            previous = current
            current = os.path.normpath(re.sub(r"\\(.)", r"\1", marker[1]))
            flags = line[marker.end() :].split()
            if current == path and "1" in flags:
                parent = previous
                returned = False
            elif current == parent and previous == path and "2" in flags:
                returned = True
            continue
        match = _DIRECTIVE.fullmatch(line)
        if not match:
            continue
        op, name, tail = match.groups()
        if current != path:
            # Different predefines, command-line options or transitive
            # definitions can explain an apparent disappearance.
            external.update((line + "\n").encode())
            table.pop(name, None)
        elif op == "undef":
            table.pop(name, None)
        elif _NAME.fullmatch(name):
            table[name] = _entry(name, tail, guards, include_guard)
    if not parent or not returned:
        return None
    table[ENVIRONMENT_KEY] = external.hexdigest()
    table[NAMES_KEY] = ALL_NAMES
    table["@path"] = path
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
    path = table.pop("@path", None)
    if (
        not path
        or classify_origin(
            path,
            getattr(parser, "_pub_header_segs", []),
            getattr(parser, "_pub_dir_segs", []),
            have_public_set=True,
        )
        != ScopeOrigin.PUBLIC_HEADER
    ):
        return None
    table[HEADER_KEY] = Path(path).name
    table[PRODUCER_KEY] = producer
    return table
