# SPDX-License-Identifier: Apache-2.0
"""Macros that expand to the specifiers and attributes of a declaration.

``API_EXPORT`` or ``API_BEGIN_DECLS`` has no value a client could read. What it
does to the library's declarations shows there, and they are compared. What it
does to a declaration a client writes with it does not: ``API_PACKED`` gives the
client's own record another layout. :func:`client_effects` names that part.
"""

from __future__ import annotations

from .cc_attributes import CC_ATTRIBUTE_BASES

__all__ = ["calling_conventions", "client_effects", "only_decorates"]

_WORDS = frozenset(
    "extern static inline __inline __inline__ __forceinline __extension__ _Noreturn "
    "noexcept restrict __restrict __restrict__ __cdecl __stdcall __fastcall "
    "__vectorcall __thiscall { }".split()
)
_CALLS = frozenset(
    "__attribute__ __attribute __declspec _Pragma __pragma throw noexcept".split()
)
#: Attributes that change neither the layout, the type nor the linkage of what a
#: client declares with them, only visibility, diagnostics and optimization.
_NO_EFFECT = frozenset(
    "visibility dllexport dllimport deprecated "
    "warn_unused_result nodiscard unused maybe_unused used nonnull returns_nonnull "
    "malloc alloc_size alloc_align assume_aligned format format_arg printf scanf "
    "pure const cold hot noinline always_inline noreturn "
    "sentinel leaf artificial flatten fallthrough access error warning "
    "no_sanitize".split()
)
#: Specifiers of the same kind, without the punctuation around them.
_NO_EFFECT_WORDS = frozenset(
    "extern extension Noreturn restrict { } cdecl stdcall fastcall vectorcall "
    "thiscall attribute declspec".split()
)
_SPELLINGS = {"forceinline": "inline", "pragma": "Pragma"}


class _Unclosed(Exception):
    pass


def only_decorates(tokens: tuple[str, ...]) -> bool:
    """Whether *tokens* are only specifiers and attributes of a declaration."""
    return _parts(tokens) is not None


def _parts(tokens: tuple[str, ...]) -> list[tuple[str, ...]] | None:
    """The specifiers and attributes *tokens* are, or None for anything else."""
    parts: list[tuple[str, ...]] = []
    at = 0
    while at < len(tokens):
        token = tokens[at]
        follows = tokens[at + 1] if at + 1 < len(tokens) else ""
        if (token in _CALLS and follows == "(") or token == follows == "[":
            try:
                end = _closing(tokens, at + (follows == "("))
            except _Unclosed:
                return None
        elif token == "extern" and follows.startswith('"'):
            end = at + 2
        elif token in _WORDS:
            end = at + 1
        else:
            return None
        parts.append(tokens[at:end])
        at = end
    return parts


def _closing(tokens: tuple[str, ...], at: int) -> int:
    depth = 0
    for i in range(at, len(tokens)):
        depth += (tokens[i] in "([") - (tokens[i] in ")]")
        if depth == 0:
            return i + 1
    raise _Unclosed


def calling_conventions(tokens: tuple[str, ...]) -> str:
    """The calling conventions a decoration names, without the usual defaults."""
    names = {t.strip("_") for t in tokens} & CC_ATTRIBUTE_BASES
    return " ".join(sorted(names - {"cdecl", "sysv_abi"}))


def client_effects(tokens: tuple[str, ...]) -> tuple[str, ...]:
    """The specifiers that change what a client declares with them, each spelled
    one way. Calling conventions are :func:`calling_conventions`' to tell."""
    found = set()
    for part in _parts(tokens) or ():
        for item in _items(part):
            if effect := _effect(item):
                found.add(effect)
    return tuple(sorted(found))


def _items(part: tuple[str, ...]) -> list[tuple[str, ...]]:
    """The attributes of one list, or the one specifier *part* is."""
    if part[0] not in ("__attribute__", "__attribute", "__declspec", "["):
        return [part]
    items: list[list[str]] = [[]]
    depth = 0
    opening = 1 if part[0] == "__declspec" else 2
    for token in part:
        depth -= token in ")]"
        if depth >= opening:
            if token == "," and depth == opening:
                items.append([])
            else:
                items[-1].append(token)
        depth += token in "(["
    return [tuple(item) for item in items if item]


def _effect(item: tuple[str, ...]) -> str:
    words = [t.strip("_") if t.isidentifier() else t for t in item]
    words = [_SPELLINGS.get(w, w) for w in words]
    if words[0] in ("gnu", "clang", "gsl") and words[1:2] == ["::"]:
        del words[:2]
    if words[0] in _NO_EFFECT | _NO_EFFECT_WORDS | CC_ATTRIBUTE_BASES:
        return ""
    if words in (["throw", "(", ")"], ["noexcept", "(", "true", ")"]):
        return "noexcept"
    if words[0] == "Pragma" and ("diagnostic" in item[2] or "visibility" in item[2]):
        return ""
    return " ".join(words)
