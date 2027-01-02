# SPDX-License-Identifier: Apache-2.0
"""Prove that two C++ type spellings of one slot name the same type.

An alias declares another name for a type ([dcl.typedef]), and a qualified and
an unqualified name can denote one entity. ``int get(int)`` and ``Num get(Num)``
under ``typedef int Num;`` are therefore one declaration, and so are ``Rec *``
and ``ns::RecP``.

A spelling does not say from where its names are looked up, and CastXML prints a
name without its scope. So a name resolves in one of three ways:

* the class or namespace that owns the slot declares it, which is where lookup
  starts ([basic.lookup.unqual]). For a CastXML spelling, every declaration of
  that name outside the owner's own template must also agree;
* an enclosing namespace declares it, in a spelling that Clang prints as
  written, and no class or using-declaration could bring in another one;
* every declaration of that name in the snapshot resolves to one type, so the
  scope does not matter.

When the frontend recorded which record or enum the slot resolves to, or its size
and encoding, only the declarations that agree are candidates. A name that nothing
declares equals only itself. In a template, a name found outside the owner could
also be a template parameter, and it proves nothing. The members of an
instantiation do not name the parameters.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, NamedTuple

from ..demangle import demangle_one_batched
from ..model.abi_fundamental import FundamentalEncoding, Indirection
from ..model.execution_cache import memoized
from ..model.lp64_scalars import lp64_scalar
from ..model.mangled_name import itanium_scope_components_with_template_positions
from ..model.source_name_table import (
    TEMPLATE_ALIAS,
    TEMPLATE_CLASS,
    USING,
    USING_DIRECTIVE,
    family_rows,
)
from ..model.special_member_identity import split_demangled_signature
from ..model.template_default_table import template_default_key
from .typedef_spelling_keys import typedef_target
from .typedef_type_identity import (
    ARITHMETIC,
    LIBRARY_NAMES,
    MAX_DEPTH,
    NO_CV,
    OPERATORS,
    PRIVATE_NAMES,
    TAGS,
    Computed,
    CType,
    CTypeNames,
    TypeNameParser,
    Unproven,
    expansion,
)

if TYPE_CHECKING:
    from ..model.abi_fundamental import AbiFundamental
    from ..model.snapshot import AbiSnapshot

#: A parameter of an alias template, by position (``model/source_name_table``).
_POSITION = re.compile(r"type-param-(\d+)(?![-\d])")
_BOUND = re.compile(r"__param_(\d+)")
_TOKEN = re.compile(r"\s*(\.\.\.|::|&&|[A-Za-z_]\w*|\d\w*|[-*&()\[\],<>])")
_NUMBER = re.compile(r"(0|[1-9]\d*|0[xX][0-9a-fA-F]+)[uUlLzZ]*")
#: Fundamental types whose C++ names are keywords ([basic.fundamental]).
_CHARACTERS = frozenset({"wchar_t", "char8_t", "char16_t", "char32_t"})
_KEYS = TAGS | {"class"}
_REFUSED = OPERATORS | {"auto", "__attribute__", "__attribute", "noexcept", "operator"}


class Scope(NamedTuple):
    """Where a declaration's unqualified names are looked up first."""

    #: The qualified class or namespace that declares it; ``None`` when unknown.
    owner: str | None
    #: Whether a name in it can be a template parameter.
    in_template: bool = False


#: A declaration outside every namespace and class.
FILE_SCOPE = Scope("")
#: A name with C linkage does not say which namespace declares it.
C_LINKAGE = Scope(None)
#: The scopes a snapshot without qualified alias names can answer for.
UNSCOPED = frozenset({FILE_SCOPE, C_LINKAGE})


@memoized(maxsize=4096)
def scope_of(symbol: str) -> Scope:
    """The scope a mangled function or variable is declared in."""
    parsed = itanium_scope_components_with_template_positions(symbol)
    if parsed is None:
        return Scope(None, in_template=True)
    components, templates = parsed
    if len(components) - 1 in templates:
        # A parameter of a member template hides the members of the class.
        return Scope(None, in_template=True)
    if not templates:
        return Scope("::".join(components[:-1]))
    text = demangle_one_batched(symbol) or ""
    split = split_demangled_signature(re.sub(r"\)[^)]*$", ")", text))
    owner = _parent(split[0] if split else text)
    return Scope(owner or None, in_template=True)


def _parent(name: str) -> str:
    """*name* without its last component; ``""`` for an unqualified name."""
    depth = 0
    for at in range(len(name) - 1, 0, -1):
        depth += (name[at] == ">") - (name[at] == "<")
        if depth == 0 and name[at - 1 : at + 1] == "::":
            return name[: at - 1]
    return ""


def _leaf(name: str) -> str:
    parent = _parent(name)
    return name[len(parent) + 2 :] if parent else name


def _template_base(name: str) -> str:
    """``ns::Box`` for ``ns::Box<int>``; other names unchanged."""
    if not name.endswith(">"):
        return name
    depth = 0
    for at in range(len(name) - 1, -1, -1):
        depth += (name[at] == ">") - (name[at] == "<")
        if depth == 0:
            return name[:at].rstrip()
    return name


#: A qualified name, and whether an alias declares it.
Declared = tuple[str, bool]


class _Read(NamedTuple):
    """What a declaration names, and what reading it cost."""

    ctype: CType | None
    names: int = 0
    depth: int = 0


_UNREAD = _Read(None)


class Slot(NamedTuple):
    """One written type and what is known about where it is written."""

    spelling: str | None
    parameter: bool
    scope: Scope
    #: The record or enum the frontend resolved the slot to: ``None`` when it
    #: did not record one, ``""`` when the slot names none.
    entity: str | None = None
    #: The recorded size and encoding of a fundamental type.
    abi: AbiFundamental | None = None


class CxxTypeNames(CTypeNames):
    """One C++ snapshot's type names, with a memo per slot."""

    TOKEN = _TOKEN

    def __init__(self, snapshot: AbiSnapshot) -> None:
        super().__init__(snapshot)
        #: CastXML prints the last component of a name, whatever was written.
        self._as_written = snapshot.ast_producer == "clang"
        width = (snapshot.ast_toolchain or {}).get("target_pointer_width")
        self._lp64 = snapshot.platform in ("elf", "macho") and width == "64"
        # Only the qualified map says which scope an alias belongs to.
        self._scoped_aliases = self._index.has_qualified or not self._index.bare
        self._templates = {_template_base(tag) for tag in self._tags if "<" in tag}
        self._templates |= (snapshot.class_template_defined or {}).keys()
        self._templates |= {
            record.qualified_name or record.name
            for record in snapshot.declarations.types
            if record.is_template_pattern
        }
        #: The scope of a declared name, and that scope without its arguments.
        self._parents: Computed[str, str] = Computed(_parent)
        self._parent_bases: Computed[str, str] = Computed(
            lambda key: _template_base(self._parents[key])
        )
        self._declared: dict[str, list[Declared]] = {}
        for key in self._index.qualified or self._index.bare:
            self._declared.setdefault(_leaf(key), []).append((key, True))
        for tag in self._tags:
            base = (_template_base(tag), False)
            entries = self._declared.setdefault(_leaf(base[0]), [])
            if base not in entries:
                entries.append(base)
        rows = snapshot.cxx_source_names
        self._templates |= family_rows(rows or {}, TEMPLATE_CLASS).keys()
        # An alias in a class template is a member of each instantiation.
        self._alias_templates = {
            key: text
            for key, text in family_rows(rows or {}, TEMPLATE_ALIAS).items()
            if _parent(key) not in self._templates
        }
        for key in self._alias_templates:
            entries = self._declared.setdefault(_leaf(key), [])
            if (key, True) not in entries:
                entries.append((key, True))
        #: Whether a using-declaration or -directive can bring in a name.
        self._using = rows is None or any(
            key.startswith((USING, USING_DIRECTIVE)) for key in rows
        )
        self._scope = FILE_SCOPE
        #: Whether the slot's scope can declare aliases that are not recorded.
        self._nameless = False
        self._entity: str | None = None
        self._abi: AbiFundamental | None = None
        #: The arguments of the alias template that is being read.
        self.bindings: tuple[CType, ...] = ()
        self._read = Computed(self._read_declaration)
        #: The aliases that are being read.
        self._open: list[str] = []
        #: The type each slot names, or ``None`` when that is not proven.
        self.slots: Computed[Slot, CType | None] = Computed(self._slot)

    def _slot(self, slot: Slot) -> CType | None:
        self._nameless = not self._scoped_aliases and slot.scope not in UNSCOPED
        self._scope = slot.scope
        if slot.scope.owner in self._templates:
            self._scope = Scope(slot.scope.owner, in_template=True)
        self._entity = None if slot.entity is None else _template_base(slot.entity)
        # The Clang backend derives the fact from its own reading of the name.
        value = (
            self._lp64
            and not self._as_written
            and slot.abi is not None
            and slot.abi.indirection is Indirection.NONE
        )
        self._abi = slot.abi if value else None
        self.bindings = ()
        return self._resolve((slot.spelling, slot.parameter))

    def _parser(self, tokens: list[str], open_names: tuple[str, ...]) -> TypeNameParser:
        return _CxxParser(self, tokens, open_names)

    def _candidates(self, name: str) -> list[Declared]:
        bare = name.removeprefix("::")
        return [
            (key, alias)
            for key, alias in self._declared.get(_leaf(bare), ())
            if (key == bare or (key.endswith("::" + bare) and bare == name))
            # Only the template itself can name a member of its pattern.
            and (
                (owner := self._parents[key]) not in self._templates
                or owner == self._scope.owner
            )
        ]

    @contextmanager
    def argument_names(self) -> Iterator[None]:
        """Template arguments are read before the name they belong to."""
        kept = self._entity, self._abi
        self._entity = self._abi = None
        yield
        self._entity, self._abi = kept

    def named(self, name: str, open_names: tuple[str, ...]) -> CType:
        if self._nameless:
            raise Unproven
        # Names in template arguments and parameter lists do not denote the
        # slot's own entity.
        entity, abi = self._entity, self._abi
        self._entity = self._abi = None
        named = self._named(name, open_names, entity, abi)
        if named[0] == "template":
            return named
        if entity is not None and _core(named)[:1] != "?":
            if _entity_of(named) != entity:
                raise Unproven
        return named

    def _named(
        self,
        name: str,
        open_names: tuple[str, ...],
        entity: str | None,
        abi: AbiFundamental | None,
    ) -> CType:
        found = self._candidates(name)
        bare = name.removeprefix("::")
        if bare.removeprefix("std::") in LIBRARY_NAMES:
            # <cstddef> and its siblings declare the C names in std too.
            bare = bare.removeprefix("std::")
            found = found or self._candidates(bare)
        if not found and bare in PRIVATE_NAMES:
            return self.arithmetic(PRIVATE_NAMES[bare].split())
        if not found:
            return ("leaf", NO_CV, f"? {bare}")
        if self._as_written and (own := self._own(name, found)):
            found = [own]
        library = not LIBRARY_NAMES.isdisjoint(open_names)
        types = {e: self._read[e, library, entity] for e in found}
        types = {e: r for e, r in types.items() if not _contradicts(r, abi, entity)}
        chosen = self._choose(name, types)
        if chosen.ctype is None:
            raise Unproven
        self.spend(chosen.names, chosen.depth)
        return chosen.ctype

    def _choose(self, name: str, types: dict[Declared, _Read]) -> _Read:
        """The candidate that *name* means in the slot's scope."""
        found = list(types)
        if own := self._own(name, found):
            others = [e for e in found if not self._sibling(e[0])]
            if self._as_written or all(
                types[e].ctype == types[own].ctype for e in others
            ):
                return types[own]
            raise Unproven
        # A member of an instantiation is spelled with its arguments replaced.
        in_pattern = self._scope.in_template and "<" not in (self._scope.owner or "")
        if in_pattern and "::" not in name:
            raise Unproven
        if near := self._enclosing(name, found):
            return types[near]
        first = next(iter(types.values()), _UNREAD)
        if any(read.ctype != first.ctype for read in types.values()):
            raise Unproven
        return first

    def _own(self, name: str, found: list[Declared]) -> Declared | None:
        """The declaration of *name* in the slot's own scope."""
        owner = self._scope.owner
        if owner is None or name.startswith("::"):
            return None
        key = f"{owner}::{name}" if owner else name
        return next((entry for entry in found if entry[0] == key), None)

    def _enclosing(self, name: str, found: list[Declared]) -> Declared | None:
        """The declaration that lookup in the enclosing namespaces finds, when
        *name* is printed as written and no other scope can supply it."""
        owner = self._scope.owner
        if owner is None or self._using or not self._as_written:
            return None
        keys = {key: entry for entry in found if (key := entry[0])}
        if name.startswith("::"):
            return keys.get(name[2:])
        near = None
        while owner and near is None:
            owner = _parent(owner)
            near = keys.pop(f"{owner}::{name}" if owner else name, None)
        # A base class could declare it.
        inherited = any(
            _parent(key) in self._tags or _parent(key) in self._templates
            for key in keys
        )
        return None if inherited else near

    def _sibling(self, key: str) -> bool:
        """Whether *key* is the same member in another instantiation of the
        slot's own class template, or in the template itself."""
        owner = self._scope.owner or ""
        base = _template_base(owner)
        return base != owner and self._parent_bases[key] == base

    def instance(
        self, key: str, arguments: tuple[CType, ...], open_names: tuple[str, ...]
    ) -> CType:
        """The type that alias template *key* names for *arguments*."""
        text = _POSITION.sub(r"__param_\1", self._alias_templates[key])
        if key in open_names or "type-param-" in text:
            raise Unproven
        outer = self._scope, self.bindings
        owner = _parent(key)
        self._scope = Scope(owner, "<" in owner or owner in self._templates)
        self.bindings = arguments
        try:
            target = self._parse(text, (*open_names, key))
        finally:
            self._scope, self.bindings = outer
        return self._alias(key, key, target, open_names)

    def completed(
        self, entity: str, arguments: tuple[CType, ...], open_names: tuple[str, ...]
    ) -> tuple[CType, ...]:
        """*arguments* with the defaults of the class template that they leave
        out ([temp.arg]/4); unchanged where a default is not known."""
        key = entity.partition(" ")[2]
        table = self._snapshot.cxx_template_defaults or {}
        defaults = table.get(template_default_key("class", key)) or ()
        owner = _parent(key)
        for text in defaults[len(arguments) :]:
            if text is None:
                break
            outer = self._scope, self.bindings
            self._scope = Scope(owner, "<" in owner or owner in self._templates)
            self.bindings = arguments
            try:
                bound = _POSITION.sub(r"__param_\1", text)
                tokens = self.tokenize(f"<{bound}>")
                parser = _CxxParser(self, tokens, (*open_names, key))
                with self.argument_names():
                    arguments = (*arguments, *parser._arguments())
            except (Unproven, IndexError):
                break
            finally:
                self._scope, self.bindings = outer
        return arguments

    def _read_declaration(self, asked: tuple[Declared, bool, str | None]) -> _Read:
        """What one declaration names, on a budget of its own. A name in a
        header can have thousands of namesakes in other classes, and each is
        read once."""
        (key, is_alias), library, entity = asked
        if key in self._alias_templates:
            return _Read(("template", NO_CV, key))
        kind = "enum" if self._tags.get(key) == "enum" else "record"
        itself = _Read(("leaf", NO_CV, f"{kind} {key}"))
        if not is_alias:
            return itself
        words = typedef_target(self._snapshot, key).split()
        if words[0] in _KEYS and len(words) == 2:
            words = words[1:]
        if words == [_leaf(key)]:
            # ``typedef struct T T;`` and ``typedef struct { ... } T;``.
            return itself
        if key in self._open or len(self._open) > MAX_DEPTH:
            return _UNREAD
        outer = self._scope, self.bindings, self._entity, self._abi
        budget = self.start()
        owner = _parent(key)
        self._scope = Scope(owner, "<" in owner or owner in self._templates)
        self.bindings, self._entity, self._abi = (), entity, None
        self._open.append(key)
        open_names = ("size_t",) if library else ()
        try:
            target = self._parse(" ".join(words), open_names)
            ctype = self._alias(key.removeprefix("std::"), key, target, open_names)
            return _Read(ctype, *self.spent())
        except (Unproven, IndexError):
            return _UNREAD
        finally:
            self._open.pop()
            self._scope, self.bindings, self._entity, self._abi = outer
            self.restore(budget)


def _contradicts(read: _Read, abi: AbiFundamental | None, entity: str | None) -> bool:
    """Whether a value of the type cannot have the recorded size and encoding,
    or leads to another record or enum than the recorded one."""
    if read.ctype is None or read.ctype[0] == "template":
        return False
    if entity and _entity_of(read.ctype) not in ("", entity):
        return True
    ctype = expansion(read.ctype)
    if abi is None:
        return False
    if ctype[0] != "leaf":
        return True
    scalar = lp64_scalar(ctype[2])
    if scalar is None or abi.lanes or scalar.size != abi.size:
        return scalar is not None and not abi.lanes
    integers = {FundamentalEncoding.SIGNED, FundamentalEncoding.UNSIGNED}
    # Plain ``char`` takes the signedness of the target.
    return (
        "char" not in ctype[2]
        and scalar.encoding is not abi.encoding
        and (scalar.encoding not in integers or abi.encoding in integers)
    )


def _core(ctype: CType) -> str:
    """The name a type leads to through pointers and references, with its kind."""
    while ctype[0] in ("*", "&", "&&", "[]", "alias"):
        ctype = ctype[-1]
    return str(ctype[2]) if ctype[0] == "leaf" else ""


def _entity_of(ctype: CType) -> str:
    """The record or enum that :func:`_core` names, if it names one."""
    kind, _, name = _core(ctype).partition(" ")
    return name if kind in ("record", "enum") else ""


class _CxxParser(TypeNameParser):
    def __init__(
        self, names: CxxTypeNames, tokens: list[str], open_names: tuple[str, ...]
    ) -> None:
        super().__init__(names, tokens, open_names)
        self.cxx = names

    def type_name(self) -> CType:
        self._spend()
        cv = set(self._qualifiers())
        words: list[str] = []
        base: CType | None = None
        while (word := self.tokens[self.at]).isidentifier() or word == "::":
            if word in _REFUSED:
                raise Unproven
            if found := self._qualifiers():
                cv |= found
            elif word in ARITHMETIC and base is None:
                words.append(self._take())
            elif word in _CHARACTERS and base is None and not words:
                self._take()
                base = ("leaf", NO_CV, word)
            elif base is None and not words:
                if word in _KEYS or word == "typename":
                    self._take()
                base = self._name()
            else:
                raise Unproven
        if base is None:
            if not words:
                raise Unproven
            base = self.names.arithmetic(words)
        return self._declarator(self._qualify(base, frozenset(cv)))

    @staticmethod
    def _qualify(base: CType, cv: frozenset[str]) -> CType:
        # cv on a name for a reference type is ignored ([dcl.ref]/1).
        if expansion(base)[0] in ("&", "&&"):
            return base
        return TypeNameParser._qualify(base, cv)

    def _name(self) -> CType:
        text = ""
        if self.tokens[self.at] == "::":
            text = self._take()
        while True:
            word = self._take()
            if not word.isidentifier() or word in _REFUSED:
                raise Unproven
            if bound := _BOUND.fullmatch(word):
                return self.cxx.bindings[int(bound[1])]
            text += word
            arguments: tuple[CType, ...] | None = None
            start = self.at
            if self.tokens[self.at] == "<":
                with self.cxx.argument_names():
                    arguments = self._arguments()
            if self.tokens[self.at] != "::":
                break
            # The scope is an instantiation: only its own spelling names it.
            text += "".join(self.tokens[start : self.at]) + self._take()
            if self.tokens[self.at] == "*":
                raise Unproven  # a pointer to member
        named = self.names.named(text, self.open_names)
        if named[0] == "template":
            if arguments is None:
                raise Unproven
            return self.cxx.instance(named[2], arguments, self.open_names)
        if arguments is None:
            return named
        if named[0] != "leaf":
            raise Unproven
        return (*named, self.cxx.completed(named[2], arguments, self.open_names))

    def _arguments(self) -> tuple[CType, ...]:
        self._take("<")
        found: list[CType] = []
        if self.tokens[self.at] == ">":
            self._take()
            return ()
        while True:
            found.append(self._constant() or self.type_name())
            token = self._take()
            if token == ">":
                return tuple(found)
            if token != ",":
                raise Unproven

    def _constant(self) -> CType | None:
        sign = "-" if self.tokens[self.at] == "-" else ""
        word = self.tokens[self.at + len(sign)]
        if word in ("true", "false") and not sign:
            value = word
        elif word[:1].isdigit() and (number := _NUMBER.fullmatch(word)):
            value = f"{sign}{int(number[1], 0)}"
        elif sign or word[:1].isdigit():
            raise Unproven
        else:
            return None
        self.at += 1 + len(sign)
        return ("value", value)

    def _declarator(self, base: CType) -> CType:
        while (token := self.tokens[self.at]) in ("*", "&", "&&"):
            self._take()
            target = expansion(base)[0]
            if token == "*":
                if target in ("&", "&&"):
                    raise Unproven
                base = ("*", self._qualifiers(), base)
            elif target in ("&", "&&"):
                raise Unproven  # reference collapsing through an alias
            else:
                base = (token, NO_CV, base)
        return self._grouped(base, ("*", "&", "&&", "("))

    def _parameters(self) -> tuple[tuple[CType, ...] | None, bool]:
        # A function pointer with no named result can still have named
        # arguments. The outer slot's identity does not constrain those.
        with self.cxx.argument_names():
            found, variadic = super()._parameters()
        # An empty list declares no parameters ([dcl.fct]/4).
        return found or (), variadic
