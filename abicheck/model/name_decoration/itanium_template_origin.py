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
from collections.abc import Callable
from typing import ClassVar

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


def _expression_step(
    name: str, i: int, stack: list[tuple[str, bool | None]]
) -> int | None:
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


def _type_done(stack: list[tuple[str, bool | None]]) -> None:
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
    if not name.startswith("_Z"):
        return None
    # vtable / VTT / typeinfo / typeinfo-name of a std type: the rest of the
    # name is that type's encoding, scanned exactly like a function's.
    start = 4 if name.startswith(("_ZTV", "_ZTT", "_ZTI", "_ZTS")) else 2
    if nested := _STD_NESTED_NAME.match(name, start):
        # Outer nested-name chain is std-scoped.
        return _Scanner(name, nested.end(), [("N", True)]).run()
    if name.startswith("St", start):
        return _Scanner(name, start + 2, []).run()
    return None


class _Scanner:
    """One left-to-right read of an encoding, from its std prefix on.

    Each ``_read_*`` step consumes one construct at ``self.i`` and answers
    ``False`` for one the scanner does not model.
    """

    def __init__(
        self, name: str, start: int, stack: list[tuple[str, bool | None]]
    ) -> None:
        self.name = name
        self.i = start
        self.stack = stack
        # "The previous token was St", which scopes the next source-name into
        # std even outside an N chain (``St14default_delete``).
        self.prev_std = True
        self.found = False

    def run(self) -> bool | None:
        while self.i < len(self.name):
            if not self._step():
                return None
        return None if self.stack else self.found

    def _step(self) -> bool:
        if self.stack and self.stack[-1] == ("L", True):
            return self._read_literal_value()
        if self.stack and self.stack[-1][0] == "X":
            return self._read_expression()
        c = self.name[self.i]
        if c.isdigit():
            return self._read_source_name()
        if reader := self._READERS.get(c):
            return reader(self)
        return self._read_plain()

    def _open(self, kind: str, width: int = 1) -> None:
        self.stack.append((kind, False))
        self.i += width

    def _own_open_scope(self) -> None:
        """Scope a nested name whose first part was just read into the runtime."""
        if self.stack and self.stack[-1] == ("N", None):
            self.stack[-1] = ("N", True)

    def _read_literal_value(self) -> bool:
        # The literal's type is done; what follows is its value.
        end = self.name.find("E", self.i)
        value = self.name[self.i : end]
        if end < 0 or not all(c.isalnum() or c == "_" for c in value):
            return False
        self.stack.pop()
        self.i = end + 1
        _type_done(self.stack)
        return True

    def _read_expression(self) -> bool:
        step = _expression_step(self.name, self.i, self.stack)
        if step is None:
            return False
        self.i, self.prev_std = step, False
        return True

    def _read_source_name(self) -> bool:
        start = self.i
        while self.name[start : start + 1].isdigit():
            start += 1
        end = start + int(self.name[self.i : start])
        if end == start or end > len(self.name):
            return False
        runtime = self.prev_std or self.name[start:end] in _RUNTIME_SCOPES
        self.i = end
        if self.stack and self.stack[-1][0] == "N":
            if self.stack[-1][1] is None:
                self.stack[-1] = ("N", runtime)
            self.found |= not self.stack[-1][1]
        else:
            self.found |= not runtime
            _type_done(self.stack)
        self.prev_std = False
        return True

    def _read_nested(self) -> bool:
        self.stack.append(("N", None))
        self.i += 1
        # cv-qualifiers on a member function's nested-name.
        while self.name[self.i : self.i + 1] in ("r", "V", "K", "R", "O"):
            self.i += 1
        self.prev_std = self.name.startswith("St", self.i)
        if self.prev_std:
            self._own_open_scope()
            self.i += 2
        return True

    def _read_arguments(self) -> bool:
        self._open(self.name[self.i])
        self.prev_std = False
        return True

    def _read_literal(self) -> bool:
        # <expr-primary>: L <type> <value> E, or L _Z <encoding> E.
        self._open("L")
        return not self.name.startswith("_Z", self.i)

    def _read_end(self) -> bool:
        if not self.stack:
            return False
        kind, _ = self.stack.pop()
        self.i += 1
        self.prev_std = False
        if kind == "N":
            _type_done(self.stack)
        return True

    def _read_substitution(self) -> bool:
        two = self.name[self.i : self.i + 2]
        if two in _STD_SUBSTITUTIONS:
            after: int | None = self.i + 2
        else:
            after = _skip_seq_id(self.name, self.i + 1, "_")
        if after is None:
            return False
        # A back-reference names an earlier component; its foreignness was
        # already judged where it first appeared. Opening a nested name with one
        # leaves that chain's scope unknown here, so its later parts are never
        # counted as evidence (treated as runtime-owned).
        self._own_open_scope()
        self.i = after
        self.prev_std = two == "St"
        return True

    def _read_parameter(self) -> bool:
        after = _skip_seq_id(self.name, self.i + 1, "_")
        if after is None:
            return False
        self.i = after
        self.prev_std = False
        return True

    def _read_constructor(self) -> bool:
        # A constructor name, else the complex-type prefix.
        code = self.name[self.i + 1 : self.i + 2]
        self.i += 2 if code and code in "12345I" else 1
        return True

    def _read_d(self) -> bool:
        code = self.name[self.i + 1 : self.i + 2]
        if not code:
            return False
        if code in "Tt":
            self._open("X", 2)  # decltype(<expression>)
            return True
        # A destructor name, or a pack expansion prefix, which is like a
        # pointer qualifier; else the Dn (nullptr_t), Di/Ds/Du/Dh/Df/Dd/De/Da/Dc
        # builtins.
        if code not in "012345p":
            if code not in "nisuhfdeac":
                return False
            _type_done(self.stack)
            self.prev_std = False
        self.i += 2
        return True

    def _read_function_type(self) -> bool:
        self._open("F")
        return True

    def _read_plain(self) -> bool:
        in_nested = bool(self.stack) and self.stack[-1][0] == "N"
        if in_nested and self.name.startswith(("aSE", "aSI"), self.i):
            # operator=, followed by the end of the name or template arguments.
            self.i += 2
            return True
        c = self.name[self.i]
        if c not in _SKIP_CHARS:
            return False
        self.i += 1
        if c not in "PRKVO":
            self.prev_std = False
            _type_done(self.stack)
        return True

    _READERS: ClassVar[dict[str, Callable[[_Scanner], bool]]] = {
        "N": _read_nested,
        "I": _read_arguments,
        "J": _read_arguments,
        "L": _read_literal,
        "E": _read_end,
        "S": _read_substitution,
        "T": _read_parameter,
        "C": _read_constructor,
        "D": _read_d,
        "F": _read_function_type,
    }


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
