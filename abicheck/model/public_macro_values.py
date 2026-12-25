# SPDX-License-Identifier: Apache-2.0
"""Context keys and value spellings of a public macro inventory.

A value is one of:

* a decimal integer, possibly negative: the expansion is an integer constant;
* ``=`` and a normalized string, character or floating literal;
* ``(a, b) body``: a function-like macro, parameters first;
* ``?=`` and the expanded tokens: something else, such as an attribute, a cast
  to a library type, or nothing at all;
* one of the markers below.
"""

from __future__ import annotations

import re

#: A replacement the header pass could not read, such as one too long to expand.
UNMODELLED_VALUE = "?"
#: The name guards the header; its replacement is not part of the contract.
GUARD_VALUE = "?guard"
#: ``#define NAME NAME``: the name keeps the meaning it has without the macro.
SELF_VALUE = "?self"
#: Prefix of a literal that is no integer constant.
LITERAL_PREFIX = "="
#: Prefix of an expansion that has no evaluated value.
TOKENS_PREFIX = "?="

#: The frontend that made the inventory, the listed public headers it covers
#: (file names joined by :data:`HEADER_SEPARATOR`), and its layout version.
PRODUCER_KEY = "@producer"
HEADER_KEY = "@header"
FORMAT_KEY = "@format"
FORMAT_VERSION = "2"
HEADER_SEPARATOR = "/"
#: Names of macros that the parse defined outside the public headers, joined by
#: spaces. :data:`UNMODELLED_VALUE` when there are too many to record.
EXTERNAL_KEY = "@external"
#: ``@env:NAME`` is a digest of a macro defined outside the project's headers
#: that a public macro depends on, or :data:`UNDEFINED_DIGEST`.
ENVIRONMENT_PREFIX = "@env:"
UNDEFINED_DIGEST = "-"
#: ``@deps:NAME`` lists the environment macros public macro NAME depends on: its
#: expansion reaches them, or a condition around its definition names them.
#: Present for a definition in an excluded branch too.
DEPENDENCY_PREFIX = "@deps:"

_INTEGER = re.compile(r"-?[0-9]+")
_NUMBER = re.compile(r"(?<![\w.])\d[\w.]*")
#: A string literal with no escape, whose text is its value.
_PLAIN_STRING = re.compile(r'(?:L|u8|u|U)?"[^"\\]*"')
#: A character array or a pointer that cannot be changed.
_CONSTANT_STRING = re.compile(r"const \w+ ?\[\d*\]|const \w+ ?\* ?const")
_QUOTED = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')


def is_integer_value(value: str) -> bool:
    return _INTEGER.fullmatch(value) is not None


def is_literal_value(value: str) -> bool:
    return value.startswith(LITERAL_PREFIX)


def is_function_like(value: str) -> bool:
    return value.startswith("(")


def is_constant(value: str) -> bool:
    """Whether the inventory states what the macro evaluates to."""
    return is_integer_value(value) or is_literal_value(value)


def is_marker(value: str) -> bool:
    """A spelling that says nothing about the replacement text."""
    return value in (UNMODELLED_VALUE, GUARD_VALUE, SELF_VALUE)


def is_text_value(value: str) -> bool:
    """The replacement is recorded, but its value is not known."""
    return value.startswith(TOKENS_PREFIX)


def is_string_value(value: str) -> bool:
    """Whether the displayed *value* is a string literal."""
    return value.endswith('"')


def is_plain_string(value: str) -> bool:
    """A string literal that has one spelling."""
    return _PLAIN_STRING.fullmatch(value) is not None


def is_constant_string_type(spelled: str) -> bool:
    """Whether a variable of this type always names one string."""
    return _CONSTANT_STRING.fullmatch(spelled) is not None


def display_value(value: str) -> str:
    """*value* as a header spells it."""
    if is_text_value(value):
        return value[len(TOKENS_PREFIX) :]
    return value[len(LITERAL_PREFIX) :] if is_literal_value(value) else value


def split_function(value: str) -> tuple[tuple[str, ...], str]:
    """The parameters and the body of a function-like macro."""
    parameters, _, body = value[1:].partition(")")
    return tuple(p.strip() for p in parameters.split(",") if p.strip()), body.strip()


def differs_only_in_numbers(old: str, new: str) -> bool:
    """Whether two replacements are the same text around different numbers.

    ``((lib_err)1)`` and ``((lib_err)2)`` have an unknown type, but not the
    same value. A quoted string takes part as text, not as a number."""

    def split(text: str) -> tuple[str, list[str]]:
        quoted = _QUOTED.findall(text)
        bare = _QUOTED.sub('""', text)
        return "\0".join([_NUMBER.sub("#", bare), *quoted]), _NUMBER.findall(bare)

    (left, before), (right, after) = split(old), split(new)
    return left == right and before != after


def macro_names(inventory: dict[str, str]) -> list[str]:
    """The macros of an inventory. A context key is never an identifier."""
    return sorted(name for name in inventory if name.isidentifier())


def incomparable_context(left: dict[str, str], right: dict[str, str]) -> list[str]:
    """The context keys that stop any comparison of two inventories."""
    differing = [
        key
        for key in (FORMAT_KEY, PRODUCER_KEY)
        if not left.get(key) or left[key] != right.get(key)
    ]
    # A header split or a new header keeps some listed name. Two sets with no
    # name in common need not describe the same interface.
    shared = {*left.get(HEADER_KEY, "").split(HEADER_SEPARATOR)} & {
        *right.get(HEADER_KEY, "").split(HEADER_SEPARATOR)
    }
    return differing if shared - {""} else [*differing, HEADER_KEY]


def environment_differs(name: str, left: dict[str, str], right: dict[str, str]) -> bool:
    """Whether *name* depends on an outside macro that differs between the
    runs. The headers do not own such a difference."""
    outside = {
        dependency
        for side in (left, right)
        for dependency in side.get(DEPENDENCY_PREFIX + name, "").split()
    }
    return any(
        left[key] != right[key]
        for key in (ENVIRONMENT_PREFIX + dependency for dependency in outside)
        if key in left and key in right
    )
