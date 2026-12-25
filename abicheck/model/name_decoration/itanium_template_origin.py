# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 abicheck contributors
"""Detect a std-namespace symbol instantiated over a non-std type.

``_guess_symbol_origin`` attributes every ``_ZNSt``/``_ZSt``-prefixed export
to the C++ runtime.  That is wrong for an *implicit instantiation* of a
standard template over one of the library's own types, e.g.
``std::_Sp_counted_deleter<dnnl_memory*, ...>::_M_dispose()``: no runtime
library can export it, because the runtime never saw ``dnnl_memory``.  The
library itself emitted it, so it is native, not a leaked dependency symbol.

This module answers one narrow question over the *mangled* name (no
demangler is required): does any Itanium ``<source-name>`` in the symbol sit
outside a ``std``/``__gnu_cxx``/``__cxxabiv1`` scope?  The scan is a small,
deliberately conservative state machine: any construct it does not model
makes it answer ``False`` ("no evidence"), so an unparsed name keeps its
existing runtime attribution rather than being reclassified on a guess.
"""

from __future__ import annotations

import re

#: Source-names that open a runtime-owned scope as a nested-name's first part.
_RUNTIME_SCOPES = frozenset(
    {
        "__gnu_cxx",
        "__cxxabiv1",
        "__cxx11",
        # Global C-library types libstdc++ itself instantiates std templates
        # over (codecvt<wchar_t, char, __mbstate_t>, fpos<__mbstate_t>, the
        # locale facets' __locale_t): runtime-owned, never the library's.
        "__mbstate_t",
        "__locale_t",
        "__locale_struct",
        "__va_list_tag",
    }
)

#: Two-letter standard substitutions (``St`` = ``::std::``; the rest name
#: std types). All of them are runtime-owned.
_STD_SUBSTITUTIONS = frozenset({"St", "Sa", "Sb", "Ss", "Si", "So", "Sd"})
_STD_NESTED_NAME = re.compile(r"Nr?V?K?[RO]?S[tabsiod]")
_LAMBDA_NAME = re.compile(r"ENr?V?K?[RO]?Ul")
_LAMBDA_CALL = re.compile(r"E[0-9]*_cl(?=[IE])")

#: Single-letter ``<builtin-type>`` codes and type qualifiers/prefixes that
#: carry no name and are simply skipped.
_SKIP_CHARS = frozenset("abcdefghijlmnostvwxyzPRKVO")


#: ``<operator-name>`` codes whose operands are all expressions.
_EXPRESSION_OPERATORS = frozenset(
    """ps ng ad de co pl mi ml dv rm an or eo aS pL mI mL dV rM aN oR eO ls rs lS
    rS eq ne lt gt le ge ss nt aa oo pp mm cm pm pt dt ds ix qu nx sz az""".split()
)


def _expression_step(name: str, i: int, stack: list[tuple[str, bool]]) -> int | None:
    """Read one token of a ``decltype`` expression at *i*; ``None`` if it is not
    modelled. The template's author wrote the expression, in terms of its
    parameters, so a name in it says nothing about the template arguments."""
    c = name[i]
    if c == "E":
        stack.pop()
        if stack and stack[-1][0] != "X":
            _type_done(stack)
        return i + 1
    if c.isdigit():
        j = i
        while name[j : j + 1].isdigit():
            j += 1
        end = j + int(name[i:j])
        return end if end <= len(name) else None
    if c == "I":
        stack.append(("I", False))
        return i + 1
    if c in "TS":
        if name[i : i + 2] == "St":
            return i + 2
        return _skip_seq_id(name, i + 1, "_")
    if name.startswith("fp", i):
        return _skip_seq_id(name, i + 2, "_")
    if name.startswith("cl", i):
        stack.append(("X", False))
        return i + 2
    return i + 2 if name[i : i + 2] in _EXPRESSION_OPERATORS else None


def _skip_seq_id(name: str, i: int, terminator: str) -> int | None:
    """Skip a ``[<seq-id>]<terminator>`` body; ``None`` if malformed."""
    while i < len(name) and (name[i].isdigit() or name[i].isupper()):
        i += 1
    if i < len(name) and name[i] == terminator:
        return i + 1
    return None


def _type_done(stack: list[tuple[str, bool]]) -> None:
    """Mark an open literal's type as consumed, so its value comes next."""
    if stack and stack[-1] == ("L", False):
        stack[-1] = ("L", True)


def has_foreign_template_argument(name: str) -> bool:
    """True when a std-prefixed *name* names a non-runtime ``<source-name>``.

    Only meaningful for names whose outer scope is ``std``, including
    cv/ref-qualified members, standard substitutions such as ``Sa`` for
    ``std::allocator``, supported local lambdas, and RTTI or vtable names.
    """
    return _scan(name) is True


def names_only_runtime_types(name: str) -> bool:
    """True when a std-prefixed *name* was read to its end and every
    ``<source-name>`` in it is runtime-owned.

    The opposite proof to :func:`has_foreign_template_argument`: a name the
    scanner cannot read, or one outside ``std``, answers ``False`` here too,
    so a caller that needs "no program-defined type" never gets it on a guess.
    """
    return _scan(name) is False


def _scan(name: str) -> bool | None:
    """Whether *name* names a non-runtime ``<source-name>``; ``None`` when
    *name* is not std-prefixed or uses a construct the scanner does not model.
    """
    if name.startswith("_ZZ"):
        return _scan_local_lambda(name[3:])
    # vtable / VTT / typeinfo / typeinfo-name of a std type: the rest of the
    # name is that type's encoding, scanned exactly like a function's.
    body = name[4:] if name.startswith(("_ZTV", "_ZTT", "_ZTI", "_ZTS")) else name[2:]
    if not name.startswith("_Z"):
        return None
    stack: list[tuple[str, bool]]
    if nested := _STD_NESTED_NAME.match(body):
        i = len(name) - len(body) + nested.end()
        # Outer nested-name chain is std-scoped.
        stack = [("N", True)]
    elif body.startswith("St"):
        i = len(name) - len(body) + 2
        stack = []
    else:
        return None
    # ``prev_std`` marks "the previous token was St", which scopes the next
    # source-name into std even outside an N chain (``St14default_delete``).
    prev_std = True
    # Whether the next source-name begins a fresh nested-name (first part).
    n = len(name)
    found = False
    while i < n:
        c = name[i]
        if stack and stack[-1] == ("L", True):
            # The literal's type is done; what follows is its value.
            while i < n and name[i] != "E":
                if not (name[i].isalnum() or name[i] == "_"):
                    return None
                i += 1
            if i >= n:
                return None
            stack.pop()  # the literal's closing E
            i += 1
            _type_done(stack)
            continue
        if stack and stack[-1][0] == "X":
            step = _expression_step(name, i, stack)
            if step is None:
                return None
            i, prev_std = step, False
            continue
        if c.isdigit():
            j = i
            while j < n and name[j].isdigit():
                j += 1
            length = int(name[i:j])
            if length <= 0 or j + length > n:
                return None
            ident = name[j : j + length]
            i = j + length
            if stack and stack[-1][0] == "N":
                kind, scoped = stack[-1]
                if scoped is None:  # type: ignore[comparison-overlap]
                    scoped = prev_std or ident in _RUNTIME_SCOPES
                    stack[-1] = (kind, scoped)
                if not scoped:
                    found = True
            else:
                if not prev_std and ident not in _RUNTIME_SCOPES:
                    found = True
                _type_done(stack)
            prev_std = False
            continue
        if c == "N":
            stack.append(("N", None))  # type: ignore[arg-type]
            i += 1
            # cv-qualifiers on a member function's nested-name.
            while i < n and name[i] in "rVKRO":
                i += 1
            if name.startswith("St", i):
                stack[-1] = ("N", True)
                i += 2
                prev_std = True
                continue
            prev_std = False
            continue
        if c in "IJ":
            stack.append((c, False))
            i += 1
            prev_std = False
            continue
        if c == "L":
            # <expr-primary>: L <type> <value> E, or L _Z <encoding> E.
            stack.append(("L", False))
            i += 1
            if name.startswith("_Z", i):
                return None
            continue
        if c == "E":
            if not stack:
                return None
            closed = stack.pop()
            i += 1
            prev_std = False
            if closed[0] == "N":
                _type_done(stack)
            continue
        if c == "S":
            two = name[i : i + 2]
            if two in _STD_SUBSTITUTIONS:
                i += 2
                prev_std = two == "St"
                if stack and stack[-1][0] == "N" and stack[-1][1] is None:
                    stack[-1] = ("N", True)
                continue
            nxt = _skip_seq_id(name, i + 1, "_")
            if nxt is None:
                return None
            # A back-reference to an earlier component; its foreignness was
            # already judged where it first appeared. Opening a nested name
            # with one leaves that chain's scope unknown here, so its later
            # parts are never counted as evidence (treated as runtime-owned).
            if stack and stack[-1][0] == "N" and stack[-1][1] is None:
                stack[-1] = ("N", True)
            i = nxt
            prev_std = False
            continue
        if c == "T":
            nxt = _skip_seq_id(name, i + 1, "_")
            if nxt is None:
                return None
            i = nxt
            prev_std = False
            continue
        if c == "C" and i + 1 < n and name[i + 1] in "12345I":
            i += 2  # constructor name
            continue
        if c == "C":
            i += 1  # complex-type prefix
            continue
        if c == "D":
            if i + 1 < n and name[i + 1] in "012345":
                i += 2  # destructor name
                continue
            if i + 1 < n and name[i + 1] == "p":
                i += 2  # pack expansion prefix, like a pointer qualifier
                continue
            if i + 1 < n and name[i + 1] in "Tt":
                stack.append(("X", False))  # decltype(<expression>)
                i += 2
                continue
            # Dn (nullptr_t), Di/Ds/Du/Dh/Df/Dd/De/Da/Dc builtins.
            if i + 1 < n and name[i + 1] in "nisuhfdeac":
                _type_done(stack)
                i += 2
                prev_std = False
                continue
            return None
        if stack and stack[-1][0] == "N" and name.startswith(("aSE", "aSI"), i):
            i += 2  # operator=, followed by the end of the name or template arguments.
            continue
        if c in _SKIP_CHARS:
            i += 1
            if c not in "PRKVO":
                prev_std = False
                _type_done(stack)
            continue
        if c == "F":
            stack.append(("F", False))
            i += 1
            continue
        return None
    if stack:
        return None
    return found


def _scan_local_lambda(body: str) -> bool | None:
    """Scan the owner, closure signature and call of a GCC Itanium lambda."""
    local = _LAMBDA_NAME.search(body)
    if local is None:
        return None
    call = _LAMBDA_CALL.search(body, local.end())
    if call is None or call.start() == local.end():
        return None
    # Use standard-owned placeholder names for fragments that are not full
    # encodings. Backreferences can name a component from an earlier fragment,
    # whose ownership was already examined there.
    components = (
        "_Z" + body[: local.start()],
        "_ZSt1f" + body[local.end() : call.start()],
        "_ZNSt2cl" + body[call.end() :],
    )
    ownership = tuple(_scan(component) for component in components)
    return None if None in ownership else any(ownership)


def _strip_local_entity(name: str) -> str | None:
    """*name* without its trailing ``E<len><entity>`` local-name entity.

    A function-local ``_ZZ<encoding>E<entity>`` object ends in the entity
    (``E1x``); the scanner above models a bare encoding, so the entity is
    removed first. The split point is the last ``E`` whose length-prefixed
    tail is exactly one identifier of the stated length. ``None`` if none fits.
    """
    for k in range(len(name) - 2, 0, -1):
        if name[k] != "E" or not name[k + 1].isdigit():
            continue
        j = k + 1
        while j < len(name) and name[j].isdigit():
            j += 1
        length = int(name[k + 1 : j])
        if length > 0 and j + length == len(name):
            return name[:k]
    return None


def has_foreign_template_argument_in_local_name(name: str) -> bool:
    """True when a function-local ``_ZZ``/``_ZGVZ`` *name* belongs to a std
    template instantiated over a non-runtime type (``std::vector<MyType>``).

    ``_ZZ<encoding>E<entity>`` (a local static) and ``_ZGVZ...`` (its guard)
    carry the enclosing function's encoding, which decides whose template
    instantiation this is. The encoding is re-read as the nested name it is,
    with the local entity removed, and given to
    :func:`has_foreign_template_argument`. Any other shape answers ``False``
    ("no evidence"), like the scanner it delegates to.
    """
    encoding = _local_name_encoding(name)
    return encoding is not None and has_foreign_template_argument(encoding)


def local_name_names_only_runtime_types(name: str) -> bool:
    """:func:`names_only_runtime_types` for a ``_ZZ``/``_ZGVZ`` local *name*:
    read through its enclosing function's encoding, ``False`` for any other
    shape."""
    encoding = _local_name_encoding(name)
    return encoding is not None and names_only_runtime_types(encoding)


def _local_name_encoding(name: str) -> str | None:
    """The enclosing function's encoding of a ``_ZZ``/``_ZGVZ`` *name*, as a
    ``_Z`` name with the local entity removed; ``None`` for any other shape."""
    if name.startswith("_ZZ"):
        body = name[3:]
    elif name.startswith("_ZGVZ"):
        body = name[5:]
    else:
        return None
    encoding = _strip_local_entity(body)
    return None if encoding is None else "_Z" + encoding
