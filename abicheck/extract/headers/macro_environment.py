# SPDX-License-Identifier: Apache-2.0
"""Which macros outside the project's headers each of its macros depends on.

A command line, a compiler or a system header defines macros of its own. A
public macro depends on one when its text names it, or when a condition around
its definition tests it, in a branch the parse did not take too. With that
recorded, a comparison can tell a changed header from a changed environment
one macro at a time.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

from ...model.macro_definitions import encode, tokens_of
from ...model.public_macro_values import (
    DEPENDENCY_PREFIX,
    ENVIRONMENT_PREFIX,
    SYSTEM_DIGEST_PREFIX,
    UNDEFINED_DIGEST,
    WIDTHS_KEY,
)

__all__ = ["Conditions", "environment_entries", "read_conditions", "widths_entry"]

_DIRECTIVE = re.compile(r"\s*#\s*(\w+)\s*(.*)")
_INCLUDED = re.compile(r'[<"]([^>"]+)[>"]')
_HAS_CALL = re.compile(r"\b__has_\w+\s*\([^()]*\)")
_NAME = re.compile(r"(?<![\w.])[A-Za-z_]\w*")


@dataclass
class Conditions:
    """The names the conditions of one header test."""

    #: macro -> the names tested around its directives.
    macros: dict[str, set[str]] = field(default_factory=dict)
    #: The same for each ``#include``, by the file name it ends in.
    includes: dict[str, set[str]] = field(default_factory=dict)


def _tested(kind: str, rest: str) -> set[str]:
    if kind in ("ifdef", "ifndef", "elifdef", "elifndef"):
        return set(_NAME.findall(rest)[:1])
    return set(_NAME.findall(_HAS_CALL.sub(" ", rest))) - {"defined"}


def read_conditions(code: str, include_guard: str | None) -> Conditions:
    """The conditions of a header whose text, without comments and with its
    lines joined, is *code*. The test of its include guard is none."""
    out = Conditions()
    open_groups: list[set[str]] = []
    for line in code.splitlines():
        directive = _DIRECTIVE.match(line)
        if directive is None:
            continue
        kind, rest = directive[1], directive[2]
        around = set().union(*open_groups) - {include_guard}
        if kind in ("if", "ifdef", "ifndef"):
            open_groups.append(_tested(kind, rest))
        elif kind.startswith("el") and open_groups:
            # An arm depends on the conditions of the arms before it.
            open_groups[-1] |= _tested(kind, rest)
        elif kind == "endif" and open_groups:
            open_groups.pop()
        elif kind in ("define", "undef") and (name := _NAME.match(rest)):
            out.macros.setdefault(name[0], set()).update(around)
        elif kind == "include" and (included := _INCLUDED.search(rest)):
            base = re.split(r"[\\/]", included[1])[-1]
            out.includes.setdefault(base, set()).update(around)
    return out


def _inherited(sources: Mapping[str, Conditions]) -> dict[str, set[str]]:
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


def _digest(tail: str) -> str:
    text = " ".join(tokens_of(encode(tail)))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def environment_entries(
    sources: Mapping[str, Conditions],
    owned: Mapping[str, str],
    environment: Mapping[str, str],
    system: Mapping[str, str],
) -> dict[str, str]:
    """The inventory entries that say what each project macro depends on.

    Each of *owned* (the live macros of the project's headers), *environment*
    (those defined before the first header) and *system* maps a name to what
    follows it in ``#define``."""
    inherited = _inherited(sources)
    tested: dict[str, set[str]] = {}
    for path, source in sources.items():
        for name, conditions in source.macros.items():
            tested.setdefault(name, set()).update(conditions, inherited[path])
    # A word of a definition is a macro only when something defines it.
    read = {
        name: {
            word
            for word in tokens_of(tail)
            if word in environment or word in tested or word in owned
        }
        for name, tail in owned.items()
    }
    entries: dict[str, str] = {}
    named: set[str] = set()
    for name in sorted({*tested, *owned}):
        found = _reached(name, tested, read, environment)
        if found:
            entries[DEPENDENCY_PREFIX + name] = " ".join(sorted(found))
            named |= found
    for name in sorted(named):
        if name in environment:
            digest = _digest(environment[name])
        elif name in system:
            digest = SYSTEM_DIGEST_PREFIX + _digest(system[name])
        else:
            digest = UNDEFINED_DIGEST
        entries[ENVIRONMENT_PREFIX + name] = digest
    return entries


def _reached(
    name: str,
    tested: Mapping[str, set[str]],
    read: Mapping[str, set[str]],
    environment: Collection[str],
) -> set[str]:
    """Every name a condition tests, and every outside macro a text reads, on
    the way to the definition of *name*. A default tests its own name."""
    found: set[str] = set()
    seen: set[str] = set()
    pending = [name]
    while pending:
        at = pending.pop()
        if at in seen:
            continue
        seen.add(at)
        conditions, words = tested.get(at, set()), read.get(at, set())
        found |= conditions | {word for word in words if word in environment}
        pending.extend(conditions | words)
    return found


def widths_entry(environment: Mapping[str, str]) -> dict[str, str]:
    """The entry for a target whose ``long`` or pointer has not 64 bits."""
    sizes = [
        environment.get(f"__SIZEOF_{kind}__", "").strip()
        for kind in ("LONG", "POINTER")
    ]
    if not all(size in ("4", "8") for size in sizes) or sizes == ["8", "8"]:
        return {}
    return {WIDTHS_KEY: " ".join(str(8 * int(size)) for size in sizes)}
