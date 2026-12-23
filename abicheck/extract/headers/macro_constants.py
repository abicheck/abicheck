# SPDX-License-Identifier: Apache-2.0
"""Observe active integer macros in a single installed header.

The preprocessing stream supplies activity and ownership. Do not promote an
include guard or a command line definition into the public source contract.
An unmodelled spelling still blocks an inference of removal.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from xml.etree.ElementTree import Element

from ...model.public_macro_values import (
    ENVIRONMENT_KEY,
    GUARD_VALUE,
    HEADER_KEY,
    PRODUCER_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
)
from ...model.vocabulary import ScopeOrigin
from ..declaration_provenance import classify_origin

MACRO_TABLE = "_abicheck_integer_macros"
_MARKER = re.compile(r'^#\s*(?:line\s+)?\d+\s+"((?:\\.|[^"\\])*)"')
_DIRECTIVE = re.compile(r"^#(define|undef)\s+([A-Za-z_]\w*)(.*)$")
_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
_GUARD = re.compile(
    r"(?m)^[ \t]*#\s*(?:ifndef\s+|if\s*!\s*defined\s*\(?\s*)([A-Za-z_]\w*)"
)
_INTEGER = re.compile(r"0[xX][a-fA-F0-9]+|0[0-7]*|[1-9][0-9]*")


def _value(tail: str) -> str:
    if not tail or not tail[0].isspace():
        return UNMODELLED_VALUE
    value = tail.strip()
    if len(value) > 128:
        return UNMODELLED_VALUE
    while value.startswith("(") and value.endswith(")"):
        value = value[1:-1].strip()
    if not _INTEGER.fullmatch(value) or len(value) > 16:
        return UNMODELLED_VALUE
    number = int(value, 8 if value.startswith("0") and value.isdigit() else 0)
    return str(number) if number <= 32767 else UNMODELLED_VALUE


def _entry(name: str, tail: str, guards: list[str]) -> str:
    if tail.split() == [name]:
        return SELF_VALUE
    # ``#ifndef OPT_A`` before a default value of ``OPT_A`` is no header guard.
    # A header guard is empty, or the header's first tested name defined as 1.
    if name in guards and (
        not tail.strip() or (name == guards[0] and tail.strip() == "1")
    ):
        return GUARD_VALUE
    return UNMODELLED_VALUE if name in guards else _value(tail)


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
    guards = _GUARD.findall(source)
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
            table[name] = _entry(name, tail, guards)
    if not parent or not returned:
        return None
    table[ENVIRONMENT_KEY] = external.hexdigest()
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
