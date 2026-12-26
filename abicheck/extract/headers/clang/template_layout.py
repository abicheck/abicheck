# SPDX-License-Identifier: Apache-2.0
"""What decides the layout of a class template's instances, as one digest.

Two releases give ``Box<int>`` the same layout when its template states the
same bases, members, alignment and virtual functions, and every declaration
these name is the same too. The rows this module makes (``template-layout`` of
``model/source_name_table``) hold a digest over exactly that closure, so equal
digests are the proof. Where the Clang AST does not say what a member's type or
alignment depends on, there is no digest: unknown is not equal.

Names are resolved by their last component to every declaration of that name at
namespace scope. That joins more than C++ lookup would, which can only make two
digests differ, as long as whatever tells lookup which of them to take is in the
digest too: the namespace of each, which namespaces are inline or named by a
using-directive, and, for a name of several namespaces, how many of its
declarations a use follows. A toolchain declaration counts by its place,
``std::`` names by their spelling.

An instance also depends on its arguments: ``T::V`` and ``T::count`` are members
of whatever ``T`` is. The ``type-layout`` rows hold a digest per type that can be
one, over all of its declaration that a template can ask about.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from ....model import source_name_table as keys
from ...declaration_provenance import is_system_header
from .ast_inner import ast_inner
from .concept_constraints import _type_param_names
from .template_default_entries import positional_spelling
from .template_rows import (
    CLASS_SPECIALIZATIONS,
    is_written_specialization,
    parameter_kinds,
    specialization_arguments,
    unnamed_spelling,
)

__all__ = ["TemplateLayouts"]

Levels = tuple[tuple[str, ...], ...]

_WORD = re.compile(r"\btype-param[-\d]+|\bstd(?:\s*::\s*\w+)+|[A-Za-z_]\w*")
_NO_DECLARATION = ("std::", "type-param")
#: Spellings whose meaning is an expression this module does not read, a call or
#: ``P()`` among them: clang writes a space before a function type's parameters.
_OPAQUE_TYPE = re.compile(
    r"\bdecltype\b|\btypeof\b|\{|<dependent type>|>\("
    r"|(?<!\bsizeof)(?<!\balignof)(?<=\w)\("
)
_FUNCTIONS = frozenset({"FunctionDecl", "CXXMethodDecl", "CXXConversionDecl"})
_STRUCTORS = frozenset({"CXXConstructorDecl", "CXXDestructorDecl"})
_ALIASES = frozenset({"TypedefDecl", "TypeAliasDecl"})
_TEMPLATES = frozenset(
    {"ClassTemplateDecl", "TypeAliasTemplateDecl", "VarTemplateDecl"}
)
_PATTERNS = _ALIASES | {"CXXRecordDecl", "VarDecl"}
#: What a type argument can name.
_ARGUMENTS = (
    _ALIASES
    | CLASS_SPECIALIZATIONS
    | {"CXXRecordDecl", "EnumDecl", "ClassTemplateDecl", "TypeAliasTemplateDecl"}
)
#: Attributes that move a member, and ones that cannot.
_LAYOUT_ATTRIBUTES = frozenset({"PackedAttr", "NoUniqueAddressAttr", "TrivialABIAttr"})
_NEUTRAL_ATTRIBUTES = frozenset(
    {
        "AbiTagAttr",
        "AnnotateAttr",
        "DeprecatedAttr",
        "FinalAttr",
        "MaybeUndefAttr",
        "OwnerAttr",
        "PointerAttr",
        "PreferredNameAttr",
        "TypeVisibilityAttr",
        "UnavailableAttr",
        "UnusedAttr",
        "VisibilityAttr",
        "WarnUnusedAttr",
        "WarnUnusedResultAttr",
    }
)
#: Members with no effect on the size, offsets or passing of an object.
_NEUTRAL_MEMBERS = frozenset(
    {
        "AccessSpecDecl",
        "EmptyDecl",
        "FriendDecl",
        "FriendTemplateDecl",
        "IndirectFieldDecl",
        "StaticAssertDecl",
        "UsingShadowDecl",
        "ConstructorUsingShadowDecl",
    }
)
#: Expressions whose JSON states everything their value depends on.
_READ_EXPRESSIONS = frozenset(
    {
        "BinaryOperator",
        "CStyleCastExpr",
        "CXXBoolLiteralExpr",
        "CXXFunctionalCastExpr",
        "CXXStaticCastExpr",
        "CharacterLiteral",
        "ConditionalOperator",
        "DeclRefExpr",
        "ImplicitCastExpr",
        "IntegerLiteral",
        "ParenExpr",
        "UnaryExprOrTypeTraitExpr",
        "UnaryOperator",
    }
)


class _Unreadable(Exception):
    """The AST does not state something the layout depends on."""


@dataclass
class _Text:
    """The canonical text of one declaration and the names it uses."""

    parts: list[str] = field(default_factory=list)
    names: set[str] = field(default_factory=set)
    #: Functions it declares: a type that calls one depends on a body.
    functions: set[str] = field(default_factory=set)


@dataclass
class _Node:
    texts: set[str] = field(default_factory=set)
    names: set[str] = field(default_factory=set)
    known: bool = True


def _children(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [child for child in ast_inner(node) if isinstance(child, dict)]


def _is_comment(node: dict[str, Any]) -> bool:
    return str(node.get("kind")).endswith("Comment")


def _width(bit_field: dict[str, Any]) -> dict[str, Any]:
    """The width expression, which stands before an initializer."""
    for child in _children(bit_field):
        if not str(child.get("kind")).endswith("Attr") and not _is_comment(child):
            return child
    raise _Unreadable("a bit-field width")


def _type_of(node: dict[str, Any]) -> str:
    kinds = node.get("type") or {}
    written, resolved = str(kinds.get("qualType") or ""), kinds.get("desugaredQualType")
    return f"{written} = {resolved}" if resolved else written


def _hash(parts: Iterable[str]) -> str:
    text = "\x1f".join(parts).encode()
    return hashlib.blake2b(text, digest_size=12).hexdigest()


class _Writer:
    """Writes one declaration's layout facts into a :class:`_Text`.

    With *members_too* it also writes what only a template that has the class as
    an argument can see: the types of its functions. A template that calls one
    is not read itself.
    """

    def __init__(self, *, members_too: bool = False) -> None:
        self.text = _Text()
        self._members_too = members_too

    def type(self, spelled: str, levels: Levels) -> None:
        spelled = unnamed_spelling(positional_spelling(spelled, levels))
        if _OPAQUE_TYPE.search(spelled):
            raise _Unreadable(spelled)
        self.text.parts.append(spelled)
        self.text.names |= {
            word
            for word in _WORD.findall(spelled)
            if not word.startswith(_NO_DECLARATION)
        }

    def expression(self, node: dict[str, Any], levels: Levels) -> None:
        kind = str(node.get("kind"))
        if kind == "ConstantExpr" and node.get("value") is not None:
            self.text.parts.append(f"value {node['value']}")
            return
        if kind == "ConstantExpr":
            pass
        elif kind not in _READ_EXPRESSIONS:
            raise _Unreadable(kind)
        self.text.parts += [
            f"{kind} {node.get('opcode')} {node.get('value')}",
            unnamed_spelling(_type_of(node)),
        ]
        if kind == "UnaryExprOrTypeTraitExpr":
            self.text.parts.append(str(node.get("name")))
            if argument := (node.get("argType") or {}).get("qualType"):
                self.type(str(argument), levels)
        elif kind == "DeclRefExpr":
            self.type(str((node.get("referencedDecl") or {}).get("name")), levels)
        elif kind.endswith("CastExpr"):
            self.type(_type_of(node), levels)
        for child in _children(node):
            self.expression(child, levels)

    def attribute(self, node: dict[str, Any], levels: Levels) -> None:
        kind = str(node.get("kind"))
        if kind in _NEUTRAL_ATTRIBUTES:
            return
        inner = _children(node)
        # ``alignas(T)`` and ``#pragma pack`` leave their argument out.
        if kind != "AlignedAttr" and kind not in _LAYOUT_ATTRIBUTES:
            raise _Unreadable(kind)
        if kind == "AlignedAttr" and not inner:
            raise _Unreadable(kind)
        self.text.parts.append(kind)
        for child in inner:
            self.expression(child, levels)

    def field(self, node: dict[str, Any], access: str, levels: Levels) -> None:
        self.text.parts.append(f"field {access} {node.get('name')}")
        self.type(_type_of(node), levels)
        for child in _children(node):
            if str(child.get("kind")).endswith("Attr"):
                self.attribute(child, levels)
        if node.get("isBitfield"):
            self.text.parts.append("width")
            self.expression(_width(node), levels)

    def enumeration(self, node: dict[str, Any], levels: Levels) -> None:
        underlying = (node.get("fixedUnderlyingType") or {}).get("qualType")
        self.text.parts.append(f"enum {node.get('name')}")
        self.type(str(underlying or ""), levels)
        for child in _children(node):
            if child.get("kind") == "EnumConstantDecl":
                self.text.parts.append(str(child.get("name")))
                for value in _children(child):
                    if not _is_comment(value):
                        self.expression(value, levels)

    def variable(self, node: dict[str, Any], levels: Levels) -> None:
        """A constant can be an array bound; no other variable can."""
        self.text.parts.append(f"variable {node.get('name')}")
        self.type(_type_of(node), levels)
        constant = node.get("constexpr") or "const" in _type_of(node).split()
        for child in _children(node) if constant else ():
            if not str(child.get("kind")).endswith("Attr") and not _is_comment(child):
                self.expression(child, levels)

    def method(self, node: dict[str, Any], levels: Levels) -> None:
        kind, name = node.get("kind"), str(node.get("name") or "")
        if kind in _FUNCTIONS:
            self.text.functions.add(name)
        if kind == "CXXConversionDecl" and node.get("constexpr"):
            raise _Unreadable("a constant conversion")
        flags = [
            flag
            for flag in ("virtual", "pure", "explicitlyDeleted", "explicitlyDefaulted")
            if node.get(flag)
        ]
        special = kind in _STRUCTORS or name == "operator="
        if node.get("virtual") or special:
            # What it takes tells a copy from a conversion; the types it names
            # do not move a member.
            spelled = positional_spelling(_type_of(node), levels) if special else name
            self.text.parts.append(f"{kind} {spelled} {' '.join(flags)}")
        if self._members_too:
            self.text.parts.append(name)
            self.type(_type_of(node), levels)

    def members(self, node: dict[str, Any], levels: Levels) -> None:
        for base in node.get("bases") or ():
            virtual = "virtual " if base.get("isVirtual") else ""
            self.text.parts.append(f"base {virtual}")
            self.type(_type_of(base), levels)
        access = "private" if node.get("tagUsed") == "class" else "public"
        for child in _children(node):
            kind = str(child.get("kind"))
            if kind == "AccessSpecDecl":
                access = str(child.get("access") or access)
            elif kind.endswith("Attr"):
                self.attribute(child, levels)
            elif kind == "FieldDecl":
                self.field(child, access, levels)
            elif kind in _NEUTRAL_MEMBERS or _is_comment(child):
                continue
            elif kind == "TemplateArgument" or kind.endswith("ParmDecl"):
                continue  # a specialization's own, written with its name
            elif not child.get("isImplicit"):
                self.declaration(child, levels)

    def declaration(self, node: dict[str, Any], levels: Levels) -> None:
        kind, name = str(node.get("kind")), str(node.get("name") or "")
        if kind == "CXXRecordDecl" or kind in CLASS_SPECIALIZATIONS:
            own = levels
            if kind in CLASS_SPECIALIZATIONS:
                own = (_type_param_names(ast_inner(node)), *levels)
                for argument in specialization_arguments(node, own):
                    self.type(argument, own)
            self.text.parts.append(f"{node.get('tagUsed')} {name}")
            if node.get("completeDefinition"):
                self.members(node, own)
                self.text.parts.append("end")
        elif kind == "EnumDecl":
            self.enumeration(node, levels)
        elif kind in _ALIASES:
            self.text.parts.append(f"alias {name}")
            self.type(_type_of(node), levels)
        elif kind == "VarDecl":
            self.variable(node, levels)
        elif kind in _FUNCTIONS or kind in _STRUCTORS:
            self.method(node, levels)
        elif kind == "FunctionTemplateDecl":
            for child in _children(node):
                if child.get("kind") in _FUNCTIONS | _STRUCTORS:
                    self.method(child, levels)
                    break
        elif kind in _TEMPLATES:
            self.template(node, levels)
        elif kind in {"UsingDecl", "NamespaceAliasDecl", "UsingTypeDecl"} or (
            kind.startswith("UnresolvedUsing")
        ):
            target = (node.get("aliasedNamespace") or {}).get("name") or name
            self.text.parts.append(f"{kind} {name}")
            self.type(str(target), levels)
        else:
            raise _Unreadable(kind)

    def template(self, node: dict[str, Any], levels: Levels) -> None:
        """The written pattern; clang nests its instantiations below it too."""
        children = ast_inner(node)
        own = (_type_param_names(children), *levels)
        self.text.parts.append(
            f"template <{', '.join(parameter_kinds(children, own))}>"
        )
        for child in _children(node):
            kind = str(child.get("kind"))
            if kind.endswith("ParmDecl"):
                self.default(child, own)
            elif kind in _PATTERNS:
                self.declaration(child, own)
                return

    def default(self, parameter: dict[str, Any], levels: Levels) -> None:
        default = parameter.get("defaultArg")
        if default is None:
            return
        if spelled := (default.get("type") or {}).get("qualType"):
            self.type(str(spelled), levels)
            return
        for argument in _children(parameter):
            if argument.get("kind") != "TemplateArgument":
                raise _Unreadable("a default argument")
            for value in _children(argument):
                self.expression(value, levels)


def _leaf(name: str) -> str:
    return name.rpartition("::")[2]


def _is_forward(node: dict[str, Any]) -> bool:
    """A class or class template declared here and defined elsewhere. One that
    gives a default argument states more than its definition."""
    if node.get("kind") == "ClassTemplateDecl":
        children = _children(node)
        pattern = next((c for c in children if c.get("kind") == "CXXRecordDecl"), {})
        return not pattern.get("completeDefinition") and not any(
            "defaultArg" in child for child in children
        )
    return node.get("kind") == "CXXRecordDecl" and not node.get("completeDefinition")


def _aligned(pattern: dict[str, Any], levels: Levels) -> list[str]:
    """What *pattern* states about its own and its members' alignment."""
    out = []
    for owner in (pattern, *_children(pattern)):
        if owner is not pattern and owner.get("kind") != "FieldDecl":
            continue
        for attribute in _children(owner):
            kind = str(attribute.get("kind"))
            if not kind.endswith("Attr") or kind in _NEUTRAL_ATTRIBUTES:
                continue
            writer = _Writer()
            try:
                writer.attribute(attribute, levels)
                text = _spelled_attribute(attribute) or " ".join(writer.text.parts)
            except _Unreadable:
                text = f"{kind} ?"
            name = "" if owner is pattern else f"{owner.get('name')}: "
            out.append(name + text)
    return out


def _bit_fields(pattern: dict[str, Any], levels: Levels) -> dict[str, str]:
    out: dict[str, str] = {}
    for member in _children(pattern):
        if member.get("kind") == "FieldDecl" and member.get("isBitfield"):
            writer = _Writer()
            try:
                writer.expression(_width(member), levels)
                text = " ".join(writer.text.parts).removeprefix("value ")
            except _Unreadable:
                text = "?"
            out[f"{len(out)} {member.get('name') or ''}"] = text
    return out


def _spelled_attribute(node: dict[str, Any]) -> str:
    kind = str(node.get("kind")).removesuffix("Attr")
    values = [c["value"] for c in _children(node) if "value" in c]
    if kind == "Aligned":
        return f"alignas({values[0]})" if values else ""
    return kind.lower()


def _virtual_functions(pattern: dict[str, Any], levels: Levels) -> list[str]:
    """The virtual bases and functions *pattern* introduces, in order."""
    out = [
        f"base {positional_spelling(_type_of(base), levels)}"
        for base in pattern.get("bases") or ()
        if base.get("isVirtual")
    ]
    for member in _children(pattern):
        overrides = any(c.get("kind") == "OverrideAttr" for c in _children(member))
        if member.get("virtual") and not overrides:
            name = str(member.get("name")).partition("<")[0]
            out.append(f"{name}: {positional_spelling(_type_of(member), levels)}")
    return out


class _Declared(NamedTuple):
    node: dict[str, Any]
    scope: str
    #: How many declarations came before it.
    place: int
    file: str


class TemplateLayouts:
    """Collects the namespace-scope declarations of one translation unit."""

    def __init__(self) -> None:
        self._declared: dict[str, list[_Declared]] = {}
        self._place = 0
        self._toolchain: dict[str, set[str]] = {}
        self._system: dict[str, bool] = {}
        self._directives: set[str] = set()
        self._unnamed: dict[str, Any] | None = None
        #: ``(name, "" or the written arguments)`` -> its definition.
        self._templates: dict[tuple[str, str], tuple[_Declared, Levels]] = {}

    def declare(self, node: dict[str, Any], scope: tuple[str, ...], file: str) -> None:
        """A declaration at namespace scope."""
        self._place += 1
        kind, name = str(node.get("kind")), _leaf(str(node.get("name") or ""))
        if not file or not kind.endswith("Decl"):
            return
        system = self._system.get(file)
        if system is None:
            system = self._system[file] = is_system_header(file)
        if kind == "NamespaceDecl":
            if node.get("isInline"):
                self._directives.add("inline " + "::".join((*scope, name)))
            # The members of an unnamed one are declared here, too.
            for child in () if name else _children(node):
                self.declare(child, scope, file)
        elif system:
            if name:
                line = (node.get("loc") or {}).get("line")
                self._toolchain.setdefault(name, set()).add(f"{file}:{line}")
        elif kind == "UsingDirectiveDecl":
            target = (node.get("nominatedNamespace") or {}).get("name")
            self._directives.add(f"{'::'.join(scope)} {target}")
        else:
            declared = _Declared(node, "::".join(scope), self._place, file)
            self._declare_named(declared, kind, name)

    def _declare_named(self, declared: _Declared, kind: str, name: str) -> None:
        node = declared.node
        if kind in CLASS_SPECIALIZATIONS and not is_written_specialization(node):
            return  # an explicit instantiation repeats its pattern
        if _is_forward(node):
            return
        names = {name}
        if kind == "EnumDecl":
            names |= {str(c.get("name")) for c in _children(node) if c.get("name")}
        if not name and kind in {"CXXRecordDecl", "EnumDecl"}:
            self._unnamed = node
        for each in names - {""}:
            self._declared.setdefault(each, []).append(declared)
            spelled = _type_of(node)
            if self._unnamed is not None and unnamed_spelling(spelled) != spelled:
                # ``typedef struct { ... } name;`` defines what it names.
                self._declared[each].append(declared._replace(node=self._unnamed))

    def template(
        self, name: str, arguments: str, node: dict[str, Any], levels: Levels, file: str
    ) -> None:
        """A complete definition of the class template *name*: its declaration,
        or the specialization written for *arguments*."""
        declared = _Declared(node, name.rpartition("::")[0], self._place, file)
        self._templates.setdefault((name, arguments), (declared, levels))

    def rows(self) -> list[tuple[str, str, str]]:
        """The rows of every template; an unknown layout has no digest."""
        written: dict[tuple[str, str], _Text] = {}
        for key, (declared, levels) in self._templates.items():
            writer = _Writer()
            try:
                writer.declaration(declared.node, levels)
            except _Unreadable:
                continue
            # A member template can name anything its class declares.
            writer.text.names |= set(key[0].split("::")[:-1])
            writer.text.parts += self._lookups(writer.text.names, declared.place)
            written[key] = writer.text
        nodes, functions = self._name_graph(
            {name for text in written.values() for name in text.names}
        )
        for text in written.values():
            functions |= text.functions
        for entry in nodes.values():
            if entry.names & functions:
                entry.known = False
        digests = _closure_digests(nodes)
        tables: dict[str, tuple[dict[str, str], str]] = {}
        out: list[tuple[str, str, str]] = []
        for (name, arguments), (declared, levels) in self._templates.items():
            table, _ = tables.setdefault(name, ({}, declared.file))
            if not arguments:
                out += self._stated(name, declared.node, levels, declared.file)
            layout = written.get((name, arguments))
            if layout is None or layout.names & functions:
                continue
            used = {n: digests.get(n, "") for n in sorted(layout.names)}
            if None not in used.values():
                table[arguments] = _hash(
                    [*layout.parts, *sorted(self._directives), json.dumps(used)]
                )
        for name, (table, file) in tables.items():
            layouts = json.dumps(table, sort_keys=True)
            out.append((keys.TEMPLATE_LAYOUT + name, layouts, file))
        return out + self._argument_rows() if tables else out

    def _argument_rows(self) -> list[tuple[str, str, str]]:
        """The rows of the types a class template can have as an argument."""
        nodes, functions = self._name_graph(set(self._declared), members_too=True)
        for entry in nodes.values():
            if entry.names & functions:
                entry.known = False
        digests = _closure_digests(nodes)
        scopes = sorted(self._directives)
        return [
            (
                keys.TYPE_LAYOUT + name,
                _hash([digest, *scopes]) if (digest := digests.get(name)) else "",
                declarations[0].file,
            )
            for name, declarations in self._declared.items()
            if any(d.node.get("kind") in _ARGUMENTS for d in declarations)
        ]

    def _lookups(self, names: Iterable[str], place: int) -> list[str]:
        """Which declarations a use at *place* can see, of each of *names* that
        several namespaces declare. An inner one hides an outer one only from
        its own declaration on."""
        out = []
        for name in sorted(names):
            declarations = self._declared.get(name, ())
            if len({d.scope for d in declarations}) > 1:
                seen = [d.scope for d in declarations if d.place < place]
                out.append(f"sees {name}: {seen}")
        return out

    @staticmethod
    def _stated(
        name: str, node: dict[str, Any], levels: Levels, file: str
    ) -> list[tuple[str, str, str]]:
        children = ast_inner(node)
        own = (_type_param_names(children), *levels)
        pattern = next(
            (
                c
                for c in children
                if isinstance(c, dict) and c.get("kind") == "CXXRecordDecl"
            ),
            {},
        )
        stated_facts: tuple[tuple[str, list[str] | dict[str, str]], ...] = (
            (keys.TEMPLATE_ALIGNMENT, _aligned(pattern, own)),
            (keys.TEMPLATE_VIRTUAL, _virtual_functions(pattern, own)),
            (keys.TEMPLATE_BIT_FIELDS, _bit_fields(pattern, own)),
        )
        return [
            (family + name, json.dumps(stated), file)
            for family, stated in stated_facts
            if stated
        ]

    def _name_graph(
        self, wanted: set[str], *, members_too: bool = False
    ) -> tuple[dict[str, _Node], set[str]]:
        """Every name reachable from *wanted*, and the functions found there."""
        nodes: dict[str, _Node] = {}
        functions: set[str] = set()
        pending = sorted(wanted)
        while pending:
            name = pending.pop()
            if name in nodes or not (name in self._declared or name in self._toolchain):
                continue
            entry = nodes[name] = _Node(texts=set(self._toolchain.get(name, ())))
            for node, scope, place, _ in self._declared.get(name, ()):
                writer = _Writer(members_too=members_too)
                try:
                    writer.declaration(node, ())
                except _Unreadable:
                    entry.known = False
                seen = self._lookups(writer.text.names, place)
                entry.texts.add(_hash([scope, *writer.text.parts, *seen]))
                entry.names |= writer.text.names
                functions |= writer.text.functions
            pending += entry.names
        return nodes, functions


def _closure_digests(nodes: dict[str, _Node]) -> dict[str, str | None]:
    """Per name, a digest over everything it reaches; ``None`` when unknown.

    Tarjan's components, iteratively: names of one cycle share a digest.
    """
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    waiting: set[str] = set()
    digests: dict[str, str | None] = {}
    for root in sorted(nodes):
        if root in index:
            continue
        work = [(root, iter(sorted(nodes[root].names & nodes.keys())))]
        index[root] = low[root] = len(index)
        stack.append(root)
        waiting.add(root)
        while work:
            name, successors = work[-1]
            for successor in successors:
                if successor not in index:
                    index[successor] = low[successor] = len(index)
                    stack.append(successor)
                    waiting.add(successor)
                    used = nodes[successor].names & nodes.keys()
                    work.append((successor, iter(sorted(used))))
                    break
                if successor in waiting:
                    low[name] = min(low[name], index[successor])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[name])
                if low[name] == index[name]:
                    _close(name, stack, waiting, nodes, digests)
    return digests


def _close(
    root: str,
    stack: list[str],
    waiting: set[str],
    nodes: dict[str, _Node],
    digests: dict[str, str | None],
) -> None:
    members = []
    while True:
        member = stack.pop()
        waiting.discard(member)
        members.append(member)
        if member == root:
            break
    reached = {n for m in members for n in nodes[m].names} - set(members)
    known = all(nodes[m].known for m in members) and all(
        digests.get(n, "") is not None for n in reached
    )
    digest = _hash(
        [f"{m}:{json.dumps(sorted(nodes[m].texts))}" for m in sorted(members)]
        + [f"{n}={digests.get(n)}" for n in sorted(reached)]
    )
    for member in members:
        digests[member] = digest if known else None
