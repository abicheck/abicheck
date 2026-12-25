# SPDX-License-Identifier: Apache-2.0
"""Record the macros that the public headers leave defined for a client.

The preprocessing stream supplies activity and ownership: which branch was
taken, and which file each definition came from. Do not promote an include
guard, a command line definition or a system header's macro into the public
source contract. What a public macro depends on outside the project's own
headers is recorded beside it, so a comparison can tell a changed header from a
changed environment.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from ...model.public_macro_values import (
    DEPENDENCY_PREFIX,
    ENVIRONMENT_PREFIX,
    EXTERNAL_KEY,
    FORMAT_KEY,
    FORMAT_VERSION,
    GUARD_VALUE,
    HEADER_KEY,
    HEADER_SEPARATOR,
    LITERAL_PREFIX,
    PRODUCER_KEY,
    SELF_VALUE,
    TOKENS_PREFIX,
    UNDEFINED_DIGEST,
    UNMODELLED_VALUE,
)
from ...model.vocabulary import ScopeOrigin
from ..declaration_provenance import classify_origin, is_system_header
from ..included_header_ownership import under_a_public_header
from ..path_aliases import source_header_alias_segments
from .c_constant_expression import (
    NotConstant,
    evaluate_integer,
    literal_text,
    normalized_text,
    tokenize,
)
from .macro_expansion import (
    MacroDefinition,
    NotExpanded,
    expand_macro,
    parse_definition,
)

MACRO_TABLE = "_abicheck_integer_macros"
_MARKER = re.compile(r'^#\s*(?:line\s+)?\d+\s+"((?:\\.|[^"\\])*)"')
_DIRECTIVE = re.compile(r"^#(define|undef)\s+([A-Za-z_]\w*)(.*)$")
#: Frontends obey these pragmas but leave them out of their ``-E`` output, so
#: the stream does not show the final definition of the name.
_SAVED = re.compile(r'\b(?:push|pop)_macro\s*\(\s*\\?"(\w+)')
_GUARD = re.compile(
    r"(?m)^[ \t]*#\s*(?:ifndef\s+|if\s*!\s*defined\s*\(?\s*)([A-Za-z_]\w*)"
)
_COMMENT = re.compile(r'"(?:\\.|[^"\\\n])*"|/\*.*?\*/|//[^\n]*', re.DOTALL)
_OPENING = re.compile(
    r"#\s*(?:ifndef\s+(\w+)|if\s*!\s*defined\s*(?:\(\s*(\w+)\s*\)|(\w+)))"
)
_SOURCE_DIRECTIVE = re.compile(r"#\s*(\w+)\s*(.*)")
_INCLUDED = re.compile(r'[<"]([^>"]+)[>"]')
_HAS_CALL = re.compile(r"\b__has_\w+\s*\([^()]*\)")
_NAME = re.compile(r"(?<![\w.])[A-Za-z_]\w*")
#: A raw string whose text could be read as a directive of the stream.
_RAW_DIRECTIVE = re.compile(
    r'R"([^\s()\\]{0,16})\((?:(?!\)\1").)*?\n[ \t]*#', re.DOTALL
)
_SIZE = re.compile(r"__SIZEOF_\w+__")
#: More names than this are not worth storing; removal is then not claimed.
_EXTERNAL_LIMIT = 20000


def _joined_code(source: str) -> list[str]:
    """The logical lines of *source*, without comments or empty lines."""
    text = _COMMENT.sub(
        lambda m: m[0] if m[0][0] == '"' else " ", source.replace("\\\n", "")
    )
    return [line.strip() for line in text.splitlines() if line.strip()]


def _include_guard(source: str) -> str | None:
    """The name whose ``#ifndef`` spans the whole header, not only a default."""
    lines = _joined_code(source)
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


@dataclass
class _Source:
    """What the text of one project header says around its definitions."""

    guards: set[str]
    include_guard: str | None
    #: Names whose ``#ifndef`` holds nothing but their own definition.
    defaults: set[str] = field(default_factory=set)
    #: ``{macro: names tested by the conditions around its directives}``, in
    #: the branches the parse excluded too.
    conditions: dict[str, set[str]] = field(default_factory=dict)
    #: The same for each ``#include``, by the file name it ends in.
    includes: dict[str, set[str]] = field(default_factory=dict)
    #: Names whose definition a pragma saves or restores.
    saved: set[str] = field(default_factory=set)


def _condition_names(kind: str, rest: str) -> set[str]:
    if kind in ("ifdef", "ifndef", "elifdef", "elifndef"):
        return set(_NAME.findall(rest)[:1])
    return set(_NAME.findall(_HAS_CALL.sub(" ", rest))) - {"defined"}


def _read_source(path: str) -> _Source | None:
    """``None`` when the stream cannot be mapped back to the file's text."""
    try:
        source = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    if re.search(r"(?m)^[ \t]*#\s*(?:line\b|[0-9])", source) or _RAW_DIRECTIVE.search(
        source
    ):
        return None
    out = _Source(set(_GUARD.findall(source)), _include_guard(source))
    out.saved.update(_SAVED.findall(source))
    lines = _joined_code(source)
    open_groups: list[set[str]] = []
    for at, line in enumerate(lines):
        directive = _SOURCE_DIRECTIVE.match(line)
        if directive is None:
            continue
        kind, rest = directive[1], directive[2]
        around = set().union(*open_groups) if open_groups else set()
        if kind in ("if", "ifdef", "ifndef"):
            open_groups.append(_condition_names(kind, rest))
        elif kind.startswith("el") and open_groups:
            # An arm depends on the conditions of the arms before it.
            open_groups[-1] |= _condition_names(kind, rest)
        elif kind == "endif" and open_groups:
            open_groups.pop()
        elif kind in ("define", "undef") and (name := _NAME.match(rest)):
            out.conditions.setdefault(name[0], set()).update(around)
            before = _OPENING.fullmatch(lines[at - 1]) if at else None
            after = lines[at + 1] if at + 1 < len(lines) else ""
            if (
                before
                and name[0] in before.groups()
                and re.fullmatch(r"#\s*endif", after)
            ):
                out.defaults.add(name[0])
        elif kind == "include" and (included := _INCLUDED.search(rest)):
            base = re.split(r"[\\/]", included[1])[-1]
            out.includes.setdefault(base, set()).update(around)
    return out


@dataclass
class _Stream:
    """The definitions left at the end of a ``-E -dD`` run."""

    macros: dict[str, MacroDefinition]
    #: Every file entered while a listed header was open, listed ones included.
    closure: set[str]


def _read_stream(text: str, listed: set[str]) -> _Stream | None:
    macros: dict[str, MacroDefinition] = {}
    keys: dict[str, str] = {}
    stack: list[str] = []
    closure: set[str] = set()
    for line in text.splitlines():
        if not line.startswith("#"):
            continue
        if marker := _MARKER.match(line):
            spelled = marker[1]
            if spelled not in keys:
                keys[spelled] = _path_key(re.sub(r"\\(.)", r"\1", spelled))
            name = keys[spelled]
            flags = line[marker.end() :].split()
            if "1" in flags:
                stack.append(name)
                if not listed.isdisjoint(stack):
                    closure.add(name)
            elif "2" in flags:
                del stack[-1:]
                if not stack or stack[-1] != name:
                    return None
            elif not stack:
                stack.append(name)
            elif stack[-1] != name:
                if len(stack) > 1 and not stack[-1].startswith("<"):
                    return None
                stack[-1] = name
            continue
        match = _DIRECTIVE.fullmatch(line)
        if not match:
            continue
        macros.pop(match[2], None)
        if match[1] == "define":
            made = parse_definition(match[3], stack[-1] if stack else "")
            if made is None:
                return None
            macros[match[2]] = made
    if len(stack) != 1 or not listed <= closure:
        return None  # The run stopped before the end of the listed headers.
    return _Stream(macros, closure)


def _path_key(name: str) -> str:
    return name if name.startswith("<") else os.path.normpath(os.path.realpath(name))


def _digest(macro: MacroDefinition | None) -> str:
    if macro is None:
        return UNDEFINED_DIGEST
    text = repr((macro.parameters, " ".join(tokenize(macro.body))))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _value(
    name: str, macros: Mapping[str, MacroDefinition], sizes: Mapping[str, int]
) -> tuple[str, set[str]]:
    """The recorded value of *name* and the macros its expansion reaches."""
    macro = macros[name]
    if macro.parameters is not None:
        body = normalized_text(tokenize(macro.body))
        value = f"({', '.join(macro.parameters)}) {body}".strip()
        return value if len(value) <= 4096 else UNMODELLED_VALUE, set()
    if macro.body == name:
        return SELF_VALUE, set()
    try:
        tokens, reached = expand_macro(name, macros)
    except NotExpanded:
        return UNMODELLED_VALUE, set()
    try:
        return str(evaluate_integer(tokens, sizes)), reached
    except NotConstant:
        pass
    literal = literal_text(tokens)
    value = (
        LITERAL_PREFIX + literal
        if literal is not None
        else TOKENS_PREFIX + normalized_text(tokens)
    )
    return value if len(value) <= 4096 else UNMODELLED_VALUE, reached


def _entry(name: str, value: str, body: str, source: _Source) -> str:
    # ``#ifndef OPT_A`` before a default value of ``OPT_A`` is no header guard.
    # A header guard is empty, or it is 1 and its test spans the header.
    if name not in source.guards:
        return value
    if not body or (name == source.include_guard and body == "1"):
        return GUARD_VALUE
    # Around other code, ``1`` can still be a guard that this cannot prove.
    if body == "1" and name not in source.defaults:
        return UNMODELLED_VALUE
    return value


def _inherited_conditions(sources: Mapping[str, _Source]) -> dict[str, set[str]]:
    """Names tested around the ``#include`` directives that lead to each file."""
    named: dict[str, list[str]] = {}
    for path in sources:
        named.setdefault(os.path.basename(path), []).append(path)
    held: dict[str, set[str]] = {path: set() for path in sources}
    pending = [path for path, source in sources.items() if source.includes]
    while pending:
        path = pending.pop()
        for base, around in sources[path].includes.items():
            for target in named.get(base, ()):
                size = len(held[target])
                held[target] |= around | held[path]
                if len(held[target]) != size:
                    pending.append(target)
    return held


def observe(text: str, headers: Path | Sequence[Path]) -> str | None:
    """Keep a scoped observation, including an affirmative empty inventory.

    The payload is independent of which included headers are public: a cached
    parse can serve runs that scope it differently."""
    if isinstance(headers, Path):
        headers = [headers]
    listed = {_path_key(str(header)) for header in headers}
    if not listed or "\ufffd" in text:
        return None
    stream = _read_stream(text, listed)
    if stream is None:
        return None
    macros = stream.macros
    project = {p for p in stream.closure if p in listed or not is_system_header(p)}
    sources: dict[str, _Source] = {}
    for path in project:
        source = _read_source(path)
        if source is None:
            return None
        sources[path] = source
    sizes = {
        name: int(macro.body)
        for name, macro in macros.items()
        if _SIZE.fullmatch(name) and macro.body.isdecimal()
    }
    inherited = _inherited_conditions(sources)
    direct: dict[str, set[str]] = {}
    for path, source in sources.items():
        for name, conditions in source.conditions.items():
            direct.setdefault(name, set()).update(conditions, inherited[path])
    saved = {name for source in sources.values() for name in source.saved}
    table: dict[str, dict[str, str]] = {
        path: dict.fromkeys(source.saved, UNMODELLED_VALUE)
        for path, source in sources.items()
        if source.saved
    }
    for name in sorted(macros):
        macro = macros[name]
        if macro.file not in sources or name.startswith("_"):
            continue
        value, reached = _value(name, macros, sizes)
        if not saved.isdisjoint({name, *reached}):
            value = UNMODELLED_VALUE
        direct.setdefault(name, set()).update(reached)
        table.setdefault(macro.file, {})[name] = _entry(
            name, value, macro.body, sources[macro.file]
        )
    owned = {name for name, macro in macros.items() if macro.file in sources}
    dependencies = _outside_dependencies(direct, owned)
    outside = {name for names in dependencies.values() for name in names}
    external = sorted(
        name for name in macros if name not in owned and not name.startswith("_")
    )
    return json.dumps(
        {
            "listed": sorted(listed),
            "macros": table,
            "dependencies": {n: sorted(d) for n, d in dependencies.items() if d},
            "environment": {n: _digest(macros.get(n)) for n in sorted(outside)},
            "external": external if len(external) <= _EXTERNAL_LIMIT else None,
        },
        sort_keys=True,
    )


def _outside_dependencies(
    direct: Mapping[str, set[str]], owned: set[str]
) -> dict[str, set[str]]:
    """The names outside the project's headers that each macro depends on,
    directly or through a macro of those headers."""
    out: dict[str, set[str]] = {}
    for name in direct:
        if name.startswith("_") and name not in owned:
            continue
        seen: set[str] = set()
        found: set[str] = set()
        pending = [name]
        while pending:
            at = pending.pop()
            if at in seen:
                continue
            seen.add(at)
            if at != name and at not in owned:
                found.add(at)
            pending.extend(direct.get(at, ()))
        out[name] = found
    return out


def _is_public(path: str, headers: list[Any], directories: list[Any]) -> bool:
    if (
        classify_origin(path, headers, directories, have_public_set=True)
        is ScopeOrigin.PUBLIC_HEADER
    ):
        return True
    # A listed header brought this one along, and they ship together.
    return (
        not directories
        and classify_origin(
            path, headers, directories, have_public_set=True, include_closure=True
        )
        is ScopeOrigin.UNKNOWN
        and any(
            under_a_public_header(segments, headers)
            for segments in source_header_alias_segments(path)
        )
    )


def _payload(root: object) -> dict[str, Any] | None:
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
    return table if isinstance(table, dict) and "listed" in table else None


def public_macro_constants(parser: object, producer: str) -> dict[str, str] | None:
    if not getattr(parser, "_have_public_set", False):
        return None
    payload = _payload(getattr(parser, "_root", None))
    if payload is None:
        return None
    headers = getattr(parser, "_pub_header_segs", [])
    directories = getattr(parser, "_pub_dir_segs", [])
    listed = [p for p in payload["listed"] if _is_public(p, headers, directories)]
    if not listed:
        return None
    table: dict[str, str] = {}
    private: list[str] = []
    for path, macros in payload["macros"].items():
        if _is_public(path, headers, directories):
            table.update(macros)
        else:
            private.extend(macros)
    table.update(_context(payload, private))
    table[FORMAT_KEY] = FORMAT_VERSION
    table[HEADER_KEY] = HEADER_SEPARATOR.join(sorted({Path(p).name for p in listed}))
    table[PRODUCER_KEY] = producer
    return table


def _context(payload: dict[str, Any], private: Iterable[str]) -> dict[str, str]:
    hidden = set(private)
    context = {}
    for name, names in payload["dependencies"].items():
        if name not in hidden:
            context[DEPENDENCY_PREFIX + name] = " ".join(names)
            for outside in names:
                digest = payload["environment"][outside]
                context[ENVIRONMENT_PREFIX + outside] = digest
    external = payload["external"]
    context[EXTERNAL_KEY] = (
        UNMODELLED_VALUE if external is None else " ".join(sorted({*external, *hidden}))
    )
    return context
