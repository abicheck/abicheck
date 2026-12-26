# SPDX-License-Identifier: Apache-2.0
"""Context keys and markers of a public macro inventory.

An inventory maps each macro name to its definition: a plain decimal integer up
to 32767 as such, every other one in the form of ``macro_definitions.encode``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

#: A definition the header pass did not record. Without :data:`NAMES_KEY` that
#: is every one that is no plain integer, and possibly a header guard.
UNMODELLED_VALUE = "?"
#: The name guards the header; its replacement is not part of the contract.
GUARD_VALUE = "?guard"
#: ``#define NAME NAME``: the name keeps the meaning it has without the macro.
#: An older snapshot records it as :data:`UNMODELLED_VALUE`.
SELF_VALUE = "?self"
NON_INTEGER_VALUES = frozenset({UNMODELLED_VALUE, GUARD_VALUE, SELF_VALUE})

#: The frontend that made the inventory, the names of the public headers it was
#: given (joined by :data:`HEADER_SEPARATOR`), and a digest of the macros defined
#: before the first header: the target's, the compiler's and the command line's.
#: An older snapshot says :data:`HEADER_SET` for several headers.
PRODUCER_KEY = "@producer"
HEADER_KEY = "@header"
ENVIRONMENT_KEY = "@environment"
HEADER_SET = "(several)"
HEADER_SEPARATOR = "/"
#: With :data:`FORMAT_VERSION` the inventory says for each macro which of those
#: outside definitions it depends on. Without it, two inventories with another
#: :data:`ENVIRONMENT_KEY` cannot be told apart from two different headers.
FORMAT_KEY = "@format"
FORMAT_VERSION = "2"
#: ``@deps:NAME`` lists the macros defined outside the project's headers that a
#: public macro depends on: a condition around its definition tests them, also in
#: a branch the parse did not take, or its text names them. ``@env:NAME`` is a
#: digest of such a macro, or :data:`UNDEFINED_DIGEST`. One that a system header
#: defines has :data:`SYSTEM_DIGEST_PREFIX` before its digest.
DEPENDENCY_PREFIX = "@deps:"
ENVIRONMENT_PREFIX = "@env:"
UNDEFINED_DIGEST = "-"
SYSTEM_DIGEST_PREFIX = "system "
#: The bits of ``long`` and of a pointer, where they are not both 64.
WIDTHS_KEY = "@widths"
#: A digest of the macros other headers define, present when there were too many
#: to record each.
UNRECORDED_KEY = "@unrecorded"
#: Present when the inventory has every public name and definition. An older
#: one has names in capitals only, so a name it lacks may still be defined.
NAMES_KEY = "@names"
ALL_NAMES = "all"
#: Before the name of a macro that is no part of the header's own contract: one
#: that starts with an underscore, and any other of a header this one includes.
#: A public macro can expand through it, so its definition is recorded.
RESERVED_MACRO_PREFIX = "@macro "
INCLUDED_MACRO_PREFIX = "@included "
#: Before the name a client includes a public header by: one the run was given,
#: and one it only reached through those. The value lists what the header
#: includes, one name per line; ``?`` precedes one under a condition.
HEADER_FILE_PREFIX = "@file "
REACHED_FILE_PREFIX = "@reached "
#: Before the name of a macro that a system header defines. One that a client may
#: not name is there when another recorded macro reads it.
SYSTEM_MACRO_PREFIX = "@system "
#: Before the name of a macro of a header that ships beside a public one, which
#: includes it, when the run states no boundary. A client gets it, so it is
#: compared; nothing says that the header itself is public.
SHIPPED_MACRO_PREFIX = "@shipped "

_INTEGER = re.compile(r"-?[0-9]+")
#: A string literal with no escape, whose text is its value.
_PLAIN_STRING = re.compile(r'(?:L|u8|u|U)?"[^"\\]*"')
#: A character array or a pointer that cannot be changed.
_CONSTANT_STRING = re.compile(r"const \w+ ?\[\d*\]|const \w+ ?\* ?const")


def is_integer_value(value: str) -> bool:
    return _INTEGER.fullmatch(value) is not None


def is_string_value(value: str) -> bool:
    """Whether the displayed *value* is a string literal."""
    return value.endswith('"')


def is_plain_string(value: str) -> bool:
    """A string literal that has one spelling."""
    return _PLAIN_STRING.fullmatch(value) is not None


def is_constant_string_type(spelled: str) -> bool:
    """Whether a variable of this type always names one string."""
    return _CONSTANT_STRING.fullmatch(spelled) is not None


def client_macros(inventory: Mapping[str, str]) -> dict[str, str]:
    """The entries of the macros a client gets by name, those of a header that
    ships beside a public one included. A context key is never an identifier."""
    shipped = {
        name.removeprefix(SHIPPED_MACRO_PREFIX): entry
        for name, entry in inventory.items()
        if name.startswith(SHIPPED_MACRO_PREFIX)
    }
    return shipped | {n: e for n, e in inventory.items() if n.isidentifier()}


def _same_headers(left: str, right: str) -> bool:
    """A header split or a new header keeps some name. Two sets with no name in
    common need not describe the same interface, unless both are whole trees."""
    if not left or not right:
        return False
    before, after = left.split(HEADER_SEPARATOR), right.split(HEADER_SEPARATOR)
    several = all(names[0] == HEADER_SET or len(names) > 1 for names in (before, after))
    return several or not {*before}.isdisjoint(after)


def incomparable_context(
    left: Mapping[str, str], right: Mapping[str, str]
) -> list[str]:
    """The context keys that stop any comparison of two inventories."""
    differing = []
    if not left.get(PRODUCER_KEY) or left[PRODUCER_KEY] != right.get(PRODUCER_KEY):
        differing.append(PRODUCER_KEY)
    if not _same_headers(left.get(HEADER_KEY, ""), right.get(HEADER_KEY, "")):
        differing.append(HEADER_KEY)
    if not left.get(FORMAT_KEY) == right.get(FORMAT_KEY) == FORMAT_VERSION:
        before, after = left.get(ENVIRONMENT_KEY), right.get(ENVIRONMENT_KEY)
        if not before or not after:
            # Nothing says what either side was read under.
            same = left.get(FORMAT_KEY) == right.get(FORMAT_KEY)
            differing.append(ENVIRONMENT_KEY if same else FORMAT_KEY)
        elif before != after:
            differing.append(ENVIRONMENT_KEY)
    if left.get(UNRECORDED_KEY) != right.get(UNRECORDED_KEY):
        differing.append(UNRECORDED_KEY)
    return differing


def dependencies(name: str, inventory: Mapping[str, str]) -> set[str]:
    """The outside macros that macro *name* of one side depends on."""
    return set(inventory.get(DEPENDENCY_PREFIX + name, "").split())


def environment_differs(
    name: str, left: Mapping[str, str], right: Mapping[str, str]
) -> bool:
    """Whether *name* depends on an outside macro that differs between the
    runs. The headers do not own such a difference.

    A system header that only one side includes is the headers' own edit."""

    def differs(key: str) -> bool:
        if key not in left or key not in right or left[key] == right[key]:
            return False
        kept = {left[key], right[key]} - {UNDEFINED_DIGEST}
        return len(kept) == 2 or not kept.pop().startswith(SYSTEM_DIGEST_PREFIX)

    outside = dependencies(name, left) | dependencies(name, right)
    return any(differs(ENVIRONMENT_PREFIX + dependency) for dependency in outside)
