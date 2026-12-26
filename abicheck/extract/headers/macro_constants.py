# SPDX-License-Identifier: Apache-2.0
"""Observe the active macros of the installed public headers.

The preprocessing stream supplies activity and ownership. Do not promote an
include guard or a command line definition into the public source contract.
A name with a leading underscore is reserved or internal, and one that a header
this one includes defines belongs there. A public macro can expand through both,
so they are recorded under another key. A definition that was not recorded still
blocks an inference of removal. What a macro depends on outside the project's own
headers is recorded beside it (:mod:`.macro_environment`).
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
    FORMAT_KEY,
    FORMAT_VERSION,
    GUARD_VALUE,
    HEADER_KEY,
    HEADER_SEPARATOR,
    INCLUDED_MACRO_PREFIX,
    NAMES_KEY,
    NON_INTEGER_VALUES,
    PRODUCER_KEY,
    RESERVED_MACRO_PREFIX,
    SELF_VALUE,
    SHIPPED_MACRO_PREFIX,
    SYSTEM_MACRO_PREFIX,
    UNMODELLED_VALUE,
    UNRECORDED_KEY,
)
from ...model.vocabulary import ScopeOrigin
from ..declaration_provenance import classify_origin, is_system_header
from ..included_header_ownership import under_a_public_header
from ..path_aliases import source_header_alias_segments
from .header_files import file_includes, header_entries
from .macro_environment import environment_entries, read_conditions, widths_entry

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
#: Macros of included headers past this many are digested, not recorded.
_MAX_INCLUDED = 4096
_WORD = re.compile(r"[A-Za-z_]\w*")
#: The preprocessed text does not show this pragma: what it restores is unknown.
_PUSHED = re.compile(r'\b(?:push|pop)_macro\s*\(\s*\\?"(\w+)')
#: A directive that gives lines another number or file.
_RENUMBERS = re.compile(r"(?m)^[ \t]*#\s*(?:line\b|[0-9])")
_STRING = re.compile(
    r"""(?P<raw>(?<!\w)(?:u8|[uUL])?R"(?P<mark>[^ ()\\\s]{0,16})\(.*?\)(?P=mark)")"""
    r"""|"(?:\\.|[^"\\\n])*"|(?<!\w)'(?:\\.|[^'\\\n])*\'""",
    re.DOTALL,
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


def _context_value(tail: str) -> str:
    """The entry of a macro that is only expanded through. One too long to record
    is a name of its text, so that a change of it still shows."""
    value = _value(tail)
    if value != UNMODELLED_VALUE:
        return value
    return f"=unrecorded_{hashlib.sha256(tail.encode()).hexdigest()[:16]}"


def _joined_code(source: str) -> str:
    """*source* without comments, each logical line on a line of its own."""
    return _COMMENT.sub(
        lambda m: m[0] if m[0][0] == '"' else " ", source.replace("\\\n", "")
    )


def _include_guard(code: str) -> str | None:
    """The name whose ``#ifndef`` spans the whole header, not only a default."""
    lines = [line.strip() for line in code.splitlines() if line.strip()]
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


def _without_raw_strings(text: str) -> str:
    """*text* without the raw strings, one of which can hold a directive line."""
    if 'R"' not in text:
        return text
    return _STRING.sub(lambda m: '""' if m["raw"] is not None else m[0], text)


def _reached(
    roots: dict[str, tuple[str, str]], system: dict[str, str]
) -> dict[str, tuple[str, str]]:
    """The *system* macros a client may name, and those that a recorded one is
    written with, as far as a definition says."""
    kept: dict[str, tuple[str, str]] = {}
    public = [name for name in system if _NAME.fullmatch(name)]
    todo = [name for _, value in roots.values() for name in _WORD.findall(value)]
    todo += public
    while todo:
        name = todo.pop()
        if name not in system or name in kept:
            continue
        value = _context_value(system[name])
        kept[name] = SYSTEM_MACRO_PREFIX, value
        todo += _WORD.findall(value)
    return kept


class _Header:
    """What the text of one header says about its guards."""

    def __init__(self, path: str) -> None:
        try:
            source = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            source = ""
        self.renumbers = _RENUMBERS.search(source) is not None
        self.pushed = frozenset(_PUSHED.findall(source))
        self._guards = set(_GUARD.findall(source))
        code = _joined_code(_without_raw_strings(source))
        self._include_guard = _include_guard(code)
        self.conditions = read_conditions(code, self._include_guard)

    def entry(self, name: str, tail: str) -> str:
        return _entry(name, tail, self._guards, self._include_guard)


#: name -> (what follows it in ``#define``, the file, whether that is a system
#: header).
_Live = dict[str, tuple[str, str, bool]]


def _live_macros(text: str, own: set[str]) -> tuple[_Live, str, list[str]] | None:
    """The macros active behind the last header of *own*, the directives before
    the first one, and the files entered that are no system header. ``None`` when
    the text does not show every header from its start to its end."""
    live: _Live = {}
    before: list[str] = []
    files: list[str] = []
    seen: set[str] = set()
    reached: list[str] = []
    system = False
    paths: dict[str, str] = {}
    for line in _without_raw_strings(text).splitlines():
        if not line.startswith("#"):
            continue
        if marker := _MARKER.match(line):
            if marker[1] not in paths:
                paths[marker[1]] = _path_key(marker[1], own)
            current = paths[marker[1]]
            flags = line[marker.end() :].split()
            system = "3" in flags or current.startswith("<")
            if "2" in flags:
                if len(files) < 2 or files[-2] != current:
                    return None
                files.pop()
            elif "1" in flags or not files:
                files.append(current)
                if "1" in flags and not (system or is_system_header(current)):
                    reached.append(current)
            else:
                files[-1] = current
            if current in own:
                seen.add(current)
            continue
        match = _DIRECTIVE.fullmatch(line)
        if not match:
            continue
        op, name, tail = match.groups()
        if not seen:
            # Different predefines or command-line options can explain an
            # apparent disappearance.
            before.append(line + "\n")
            continue
        live.pop(name, None)
        if op == "define" and files:
            path = files[-1]
            live[name] = tail, path, system or is_system_header(path)
    if seen != own or (files and files[-1] in own) or len(files) != 1:
        return None
    return live, "".join(before), reached


def _path_key(spelled: str, own: set[str]) -> str:
    """The file a line marker names; *own* has the resolved names of the headers
    that were given, and the text can name one through a link."""
    path = os.path.normpath(re.sub(r"\\(.)", r"\1", spelled))
    if path in own or path.startswith("<"):
        return path
    resolved = os.path.realpath(path)
    return resolved if resolved in own else path


def _definitions(directives: str) -> dict[str, str]:
    """The macros left defined behind *directives*."""
    out: dict[str, str] = {}
    for line in directives.splitlines():
        if match := _DIRECTIVE.fullmatch(line):
            out.pop(match[2], None)
            if match[1] == "define":
                out[match[2]] = match[3]
    return out


def observe(text: str, *headers: Path) -> str | None:
    """Keep a scoped observation, including an affirmative empty inventory."""
    try:
        own = {os.path.normpath(header.resolve(strict=True)) for header in headers}
    except OSError:
        return None
    texts = {path: _Header(path) for path in own}
    if not own or "\ufffd" in text or any(h.renumbers for h in texts.values()):
        return None
    found = _live_macros(text, own)
    if found is None:
        return None
    live, before, reached = found
    table: dict[str, str] = {}
    included: dict[str, tuple[str, str]] = {}
    system: dict[str, str] = {}
    origins: dict[str, str] = {}
    entries: dict[str, str] = {}
    for name, (tail, path, is_system) in live.items():
        public = _NAME.fullmatch(name)
        if public:
            if path not in texts:
                texts[path] = _Header(path)
            origins[name] = path
            entries[name] = texts[path].entry(name, tail)
        if public and path in own:
            table[name] = entries.pop(name)
        elif is_system:
            system[name] = tail
        else:
            prefix = INCLUDED_MACRO_PREFIX if public else RESERVED_MACRO_PREFIX
            included[name] = prefix, _context_value(tail)
    for path in {*reached} - texts.keys():
        texts[path] = _Header(path)
    for path, header in sorted(texts.items()):
        for name in header.pushed:
            # The text can show such a macro undefined although a pragma
            # restores it.
            (table if origins.setdefault(name, path) in own else entries)[name] = (
                UNMODELLED_VALUE
            )
    dropped: list[str] = []
    if len(included) > _MAX_INCLUDED:
        dropped.append(json.dumps(included, sort_keys=True))
        entries = {n: e for n, e in entries.items() if n not in included}
        included = {}
    context = _reached(included | {n: ("", v) for n, v in table.items()}, system)
    if len(context) > _MAX_INCLUDED:
        dropped.append(json.dumps(context, sort_keys=True))
        context = {}
    table.update((prefix + n, v) for n, (prefix, v) in (context | included).items())
    table[ENVIRONMENT_KEY] = hashlib.sha256(before.encode()).hexdigest()
    if dropped:
        table[UNRECORDED_KEY] = hashlib.sha256("".join(dropped).encode()).hexdigest()
    environment = _definitions(before)
    project = own | {*reached}
    table |= environment_entries(
        {path: texts[path].conditions for path in sorted(project)},
        {n: tail for n, (tail, path, _) in live.items() if path in project},
        environment,
        {n: tail for n, (tail, path, _) in live.items() if path not in project},
    )
    table |= widths_entry(environment)
    table[NAMES_KEY] = ALL_NAMES
    table[FORMAT_KEY] = FORMAT_VERSION
    table["@paths"] = json.dumps(sorted(own))
    table["@files"] = json.dumps(file_includes(reached, own))
    table["@origins"] = json.dumps(origins, sort_keys=True)
    table["@entries"] = json.dumps(entries, sort_keys=True)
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
    segments = getattr(parser, "_pub_header_segs", [])
    directories = getattr(parser, "_pub_dir_segs", [])

    def is_public(path: str) -> bool:
        origin = classify_origin(path, segments, directories, have_public_set=True)
        return origin == ScopeOrigin.PUBLIC_HEADER

    def ships_beside_one(path: str) -> bool:
        """Whether a public header brought *path* along and the run states no
        boundary between the two."""
        origin = classify_origin(
            path, segments, directories, have_public_set=True, include_closure=True
        )
        return (
            not directories
            and origin is ScopeOrigin.UNKNOWN
            and any(
                under_a_public_header(parts, segments)
                for parts in source_header_alias_segments(path)
            )
        )

    try:
        paths = json.loads(table.pop("@paths", "[]"))
        origins = json.loads(table.pop("@origins", "{}"))
        entries = json.loads(table.pop("@entries", "{}"))
        files = json.loads(table.pop("@files", "{}"))
    except ValueError:
        return None
    public = {path for path in {*paths, *origins.values()} if is_public(path)}
    if public.isdisjoint(paths):
        return None
    # A parsed header the caller does not call public is only included by one, and
    # an included header that the caller calls public has a contract of its own,
    # also under ``/usr/include``.
    shipped = {path for path in {*origins.values()} - public if ships_beside_one(path)}
    for name, path in origins.items():
        if path in shipped and name in entries:
            for prefix in (INCLUDED_MACRO_PREFIX, SYSTEM_MACRO_PREFIX):
                table.pop(prefix + name, None)
            table[SHIPPED_MACRO_PREFIX + name] = entries[name]
        elif path in public and name in entries:
            for prefix in (INCLUDED_MACRO_PREFIX, SYSTEM_MACRO_PREFIX):
                table.pop(prefix + name, None)
            table[name] = entries[name]
        elif path not in public and name in table:
            value = table.pop(name)
            if value not in NON_INTEGER_VALUES:
                table[INCLUDED_MACRO_PREFIX + name] = value
    # The text of a reached file says nothing about whether a client may name it.
    shown = {path: includes for path, includes in files.items() if is_public(path)}
    table.update(header_entries(shown, directories))
    given = sorted({Path(path).name for path in paths if path in public})
    table[HEADER_KEY] = HEADER_SEPARATOR.join(given)
    table[PRODUCER_KEY] = producer
    return table
