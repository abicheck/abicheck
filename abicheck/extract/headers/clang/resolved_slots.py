# SPDX-License-Identifier: Apache-2.0
"""The resolved type of each declaration slot in a Clang JSON AST.

An alias declaration carries its target as a type tree whose nodes name
declaration ids; :class:`_Resolver` reads those directly. Every other slot
carries text only, which :mod:`.type_text` parses and
:mod:`.type_scopes` looks up. When Clang also printed the desugared type of a
slot, both texts must give one answer.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from ....model.name_decoration.macho_underscore import is_darwin_target
from ....model.resolved_type import (
    ALIGNMENT_SLOT,
    FIELD_SLOT,
    RETURN_SLOT,
    TAG_SLOT,
    TYPEDEF_SLOT,
    VARIABLE_SLOT,
    RType,
    Unresolved,
    arithmetic,
    array,
    function,
    leaf,
    member_pointer,
    parameter,
    parameter_slot,
    pointer,
    qualify,
    render,
    slot_key,
)
from ..convention_macros import stored_convention_macros
from .ast_inner import ast_inner, stated_flag
from .context import undecorated_symbol
from .member_layout import INERT_ATTRIBUTES, layout_attributes
from .type_scopes import END, Entity, Scope, TypeScopes
from .type_text import NameLookup, parse_type, split_return
from .typedef_tags import own_tag
from .var_alignment import alias_alignment_bits

__all__ = ["resolved_slot_types"]

_POINTERS = {
    "PointerType": "*",
    "LValueReferenceType": "&",
    "RValueReferenceType": "&&",
}
_SUGAR = frozenset(
    {
        "ElaboratedType",
        "ParenType",
        "SubstTemplateTypeParmType",
        "TemplateSpecializationType",
        "UsingType",
        "MacroQualifiedType",
        "DecltypeType",
        "AutoType",
        "TypeOfType",
        "TypeOfExprType",
        "UnaryTransformType",
        "PackIndexingType",
        "DecayedType",
        "AdjustedType",
        "DeducedTemplateSpecializationType",
    }
)
#: Conventions Clang names on a function type that are the platform default.
_DEFAULT_CONVENTIONS = frozenset({"cdecl"})
_MAX_DEPTH = 64
#: How Clang prints a member's unnamed class or enum, and the word that stands for it.
_UNNAMED_TEXT = re.compile(
    r"(?:(?:struct|union|class|enum) )?(?:\w+::)*\((?:unnamed|anonymous)[^()]*\)"
)
_UNNAMED = "abicheck_unnamed_member"


def _type_children(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        child
        for child in ast_inner(node)
        if isinstance(child, dict) and str(child.get("kind", "")).endswith("Type")
    ]


def _attributes(node: dict[str, Any]) -> set[str]:
    return {
        str(child.get("kind"))
        for child in ast_inner(node)
        if isinstance(child, dict) and str(child.get("kind", "")).endswith("Attr")
    }


class _Resolver(NameLookup):
    def __init__(self, root: dict[str, Any], default_convention: str) -> None:
        self.scopes = TypeScopes(root, self._base_scope)
        self.default_conventions = _DEFAULT_CONVENTIONS | {default_convention}
        self._aliases: dict[int, RType | None] = {}
        #: A text's type and the latest declaration it relies on.
        self._texts: dict[tuple[str, int], tuple[RType, int] | None] = {}
        self._arguments: dict[int, tuple[str, ...] | None] = {}
        self._macros: dict[str, set[str]] | None = None
        self.root = root
        self.defined_macros: dict[str, str] | None = None
        #: The types template arguments were written from, by their text.
        self._rendered: dict[str, RType] = {}
        self._depth = 0

    # -- type trees ---------------------------------------------------------

    def tree(self, node: dict[str, Any], depth: int = 0) -> RType:
        kind = str(node.get("kind"))
        if depth > _MAX_DEPTH or node.get("isDependent"):
            raise Unresolved
        children = _type_children(node)
        if kind == "BuiltinType":
            text = str((node.get("type") or {}).get("qualType"))
            return arithmetic(text) or leaf(text)
        if kind in ("RecordType", "EnumType", "InjectedClassNameType"):
            return self._declared(node, depth)
        if kind == "TypedefType":
            entity = self.scopes.by_id.get(str((node.get("decl") or {}).get("id")))
            if entity is not None and entity.is_alias:
                return self.alias(entity, depth + 1)
            if len(children) == 1:
                raise Unresolved  # its attributes were not seen
        if not children:
            raise Unresolved
        if kind == "QualType":
            qualifiers = str(node.get("qualifiers") or "").split()
            return qualify(
                self.tree(children[-1], depth + 1),
                *(q for q in qualifiers if q in ("const", "volatile")),
            )
        if kind in _POINTERS:
            return pointer(self.tree(children[0], depth + 1), _POINTERS[kind])
        if kind in _SUGAR:
            return self.tree(children[-1], depth + 1)
        if kind == "AttributedType":
            # Children: the type as modified, then the equivalent type.
            return self.tree(children[-1], depth + 1)
        if kind in ("ConstantArrayType", "IncompleteArrayType"):
            bound = str(node.get("size", "")) if kind[0] == "C" else ""
            return array(self.tree(children[0], depth + 1), bound)
        if kind == "MemberPointerType" and len(children) == 2:
            # The class node is printed last, after the member's type.
            texts = [str((c.get("type") or {}).get("qualType")) for c in children]
            whole = str((node.get("type") or {}).get("qualType"))
            owner = 1 if texts[1] + "::*" in whole else 0
            return member_pointer(
                render(self.tree(children[owner], depth + 1)),
                self.tree(children[1 - owner], depth + 1),
            )
        if kind == "FunctionProtoType":
            return self._function(node, children, depth)
        raise Unresolved

    def _function(
        self, node: dict[str, Any], children: list[dict[str, Any]], depth: int
    ) -> RType:
        suffix = "".join(f" {q}" for q in ("const", "volatile") if node.get(q))
        suffix += {"&": " &", "&&": " &&"}.get(str(node.get("refQualifier")), "")
        spec = node.get("exceptionSpec")
        if spec in ("noexcept", "basic_noexcept", "noexcept_true"):
            suffix += " noexcept"
        elif spec:
            raise Unresolved
        convention = str(node.get("cc") or "cdecl")
        if convention not in self.default_conventions:
            suffix += f" __attribute__(({convention}))"
        types = [self.tree(child, depth + 1) for child in children]
        return function(types[0], types[1:], stated_flag(node, "variadic"), suffix)

    def _declared(self, node: dict[str, Any], depth: int) -> RType:
        entity = self.scopes.by_id.get(str((node.get("decl") or {}).get("id")))
        if entity is None:
            raise Unresolved
        return self.entity_type(entity, depth)

    # -- declarations -------------------------------------------------------

    def alias(self, entity: Entity, depth: int = 0) -> RType:
        key = id(entity.node)
        if key in self._aliases:
            known = self._aliases[key]
            if known is None:
                raise Unresolved
            return known
        self._aliases[key] = None
        if _attributes(entity.node) - INERT_ATTRIBUTES:
            raise Unresolved  # more than another name for its target
        children = _type_children(entity.node)
        if len(children) != 1:
            raise Unresolved
        known = self._aliases[key] = self.tree(children[0], depth)
        return known

    def entity_type(self, entity: Entity, depth: int = 0) -> RType:
        if entity.is_alias:
            return self.alias(entity, depth)
        if entity.is_template:
            raise Unresolved
        return leaf(self._path(entity, depth))

    def _path(self, entity: Entity, depth: int = 0) -> str:
        node = entity.node
        name = str(node.get("name") or "")
        if not name:
            named = self.scopes.linkage_names.get(str(node.get("id")))
            if named is None:
                return self._shape(entity, depth)
            entity, name = named, str(named.node.get("name"))
            if any(not e.is_alias for e in named.scope.types.get(name, ())):
                raise Unresolved  # C: another type is ``struct name``
        elif entity.kind == "ClassTemplateSpecializationDecl":
            name += f"<{', '.join(self.arguments(entity))}>"
        return "::".join((*self._scope_names(entity.scope), name))

    def record_name(self, entity: Entity) -> str:
        """The name the parser gives *entity*'s record."""
        if not entity.node.get("name") and str(entity.node.get("id")) not in (
            self.scopes.linkage_names
        ):
            raise Unresolved
        return self._path(entity)

    def _scope_names(self, scope: Scope) -> list[str]:
        names: list[str] = []
        current: Scope | None = scope
        while current is not None and current.parent is not None:
            if current.record is not None:
                owner = self.scopes.by_id.get(str(current.record.get("id")))
                if owner is None:
                    raise Unresolved
                return [self._path(owner), *names]
            names.insert(0, current.name)
            current = current.parent
        return names

    def _shape(self, entity: Entity, depth: int) -> str:
        """An unnamed class spelled by its members, so neither its file nor its
        line is part of the type."""
        node = entity.node
        if entity.kind == "EnumDecl":
            return _enum_shape(node)
        if (
            depth > _MAX_DEPTH
            or not node.get("completeDefinition")
            or node.get("bases")
        ):
            raise Unresolved
        stated = layout_attributes(node)
        head = f"[{stated}]" if stated else ""
        members = []
        scope = self.scopes.record_scopes.get(str(node.get("id")), entity.scope)
        unnamed: dict[str, Any] | None = None
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            if child.get("kind") in ("CXXRecordDecl", "RecordDecl", "EnumDecl"):
                if not child.get("name"):
                    unnamed = child
                continue
            if child.get("kind") != "FieldDecl":
                continue
            width = ""
            if child.get("isBitfield"):
                values = [c.get("value") for c in ast_inner(child) if c]
                width = str(values[0]) if values else "?"
            text = render(self.member(child, scope, unnamed, depth))
            placed = width + layout_attributes(child, text)
            members.append(f"{child.get('name', '')}:{placed}:{text};")
        return f"{node.get('tagUsed', 'struct')}{head}{{{''.join(members)}}}"

    def member(
        self,
        node: dict[str, Any],
        scope: Scope,
        unnamed: dict[str, Any] | None,
        depth: int = 0,
    ) -> RType:
        """The type of a data member; *unnamed* is the class or enum without a
        name declared last before it, which its type text can only point at."""
        info = node.get("type") or {}
        written = str(info.get("qualType"))
        if "(unnamed" not in written and "(anonymous" not in written:
            return self.slot(info, scope, self.scopes.positions[id(node)])
        if unnamed is None:
            raise Unresolved
        declared = self.scopes.by_id[str(unnamed.get("id"))]
        shape = self.argument_text(leaf(self._shape(declared, depth + 1)))
        written = _UNNAMED_TEXT.sub(_UNNAMED, written)
        return parse_type(written, scope, self, bindings={_UNNAMED: shape})

    def arguments(self, entity: Entity) -> tuple[str, ...]:
        """A specialization's canonical arguments, defaults included."""
        key = id(entity.node)
        if key not in self._arguments:
            self._arguments[key] = None
            self._arguments[key] = tuple(
                text
                for child in ast_inner(entity.node)
                if isinstance(child, dict) and child.get("kind") == "TemplateArgument"
                for text in self._argument(child)
            )
        known = self._arguments[key]
        if known is None:
            raise Unresolved
        return known

    def _argument(self, node: dict[str, Any]) -> Iterator[str]:
        types = _type_children(node)
        if types:
            yield self.argument_text(self.tree(types[0]))
        elif "value" in node:
            yield str(node["value"])
        elif node.get("isPack") or not node.get("isExpr") and "type" not in node:
            packed = [c for c in ast_inner(node) if isinstance(c, dict)]
            if not packed and not node.get("isPack"):
                raise Unresolved  # a template argument, which Clang does not name
            if not all(c.get("kind") == "TemplateArgument" for c in packed):
                raise Unresolved
            for child in packed:
                yield from self._argument(child)
        else:
            raise Unresolved

    # -- type text ----------------------------------------------------------

    def text(self, spelling: str, scope: Scope, point: int) -> RType:
        """The type *spelling* means where *point* is in *scope*."""
        key = (spelling, id(scope))
        if key not in self._texts:
            self._texts[key] = None
            if self._depth > _MAX_DEPTH:
                raise Unresolved
            self._depth += 1
            try:
                rtype, latest = self._parse(spelling, scope, END)
                self._texts[key] = (rtype, latest)
            finally:
                self._depth -= 1
        known = self._texts[key]
        if known is None:
            raise Unresolved
        if known[1] > point:
            # A later declaration took the name over.
            return self._parse(spelling, scope, point)[0]
        return known[0]

    def _parse(
        self,
        spelling: str,
        scope: Scope,
        point: int,
        bindings: dict[str, str] | None = None,
    ) -> tuple[RType, int]:
        outer = self.scopes.point, self.scopes.latest
        self.scopes.point, self.scopes.latest = point, 0
        try:
            rtype = parse_type(spelling, scope, self, bindings=bindings)
            return rtype, self.scopes.latest
        finally:
            self.scopes.point, self.scopes.latest = outer

    def slot(self, info: Any, scope: Scope, point: int) -> RType:
        """The type of a slot from its ``type`` object."""
        if not isinstance(info, dict):
            raise Unresolved
        written = str(info.get("qualType") or "")
        desugared = info.get("desugaredQualType")
        alias = self.scopes.by_id.get(str(info.get("typeAliasDeclId")))
        if alias is not None and alias.is_alias:
            target = self.alias(alias)
            return qualify(target, *_added_qualifiers(written, alias))
        if not desugared or desugared == written:
            return self.text(written, scope, point)
        # The desugared text is canonical at its outermost level. It is the
        # only answer for ``auto``, ``decltype`` and dependent members.
        answer = self.text(str(desugared), scope, point)
        try:
            other = self.text(written, scope, point)
        except Unresolved:
            return answer
        if other != answer:
            raise Unresolved
        return answer

    def name(self, parts: Any, scope: Scope, tag: bool, rooted: bool) -> RType:
        found: Entity | Scope | None = None
        for i, (word, args) in enumerate(parts):
            last = i == len(parts) - 1
            if found is None:
                found = self.scopes.lookup(word, scope, rooted=rooted, tag=tag and last)
            else:
                found = self.scopes.member(
                    word, self._entity_scope(found), tag=tag and last
                )
            if args is not None:
                found = self._specialize(found, args, scope)
                if isinstance(found, tuple):
                    if not last:
                        raise Unresolved
                    return found
        if not isinstance(found, Entity):
            raise Unresolved
        return self.entity_type(found)

    def declared_alias(self, word: str, scope: Scope) -> RType | None:
        try:
            found = self.scopes.lookup(word, scope, rooted=False, tag=False)
        except Unresolved:
            return None
        if not isinstance(found, Entity) or not found.is_alias:
            return None
        return self.entity_type(found)

    def value_type(self, name: str, scope: Scope, called: bool) -> RType:
        node = self.scopes.value(name, scope)
        owner = self.scopes.member_scopes[id(node)]
        is_function = node.get("kind") in ("FunctionDecl", "CXXMethodDecl")
        if called != is_function:
            raise Unresolved
        info = split_return(node.get("type")) if called else node.get("type")
        rtype = self.slot(info, owner, self.scopes.positions[id(node)])
        # A call's result loses the qualifiers of a type that is no class.
        if called and rtype[1]:
            raise Unresolved
        return rtype

    def argument_text(self, rtype: RType) -> str:
        text = render(rtype)
        self._rendered.setdefault(text, rtype)
        return text

    def argument_type(self, text: str) -> RType:
        if text not in self._rendered:
            raise Unresolved
        return self._rendered[text]

    def is_default(self, convention: str) -> bool:
        return convention in self.default_conventions

    def _entity_scope(self, found: Entity | Scope) -> Scope:
        if isinstance(found, Entity) and found.is_alias:
            raise Unresolved
        return self.scopes.scope_of(found)

    def _base_scope(self, spelling: str, scope: Scope, point: int) -> Scope:
        rtype = self.text(spelling, scope, point)
        if rtype[0] != "leaf":
            raise Unresolved
        for entity in self._class_entities(render(rtype)):
            if self._path(entity) == rtype[2]:
                return self.scopes.scope_of(entity)
        raise Unresolved

    def _class_entities(self, name: str) -> Iterator[Entity]:
        if self._by_path is None:
            self._by_path = {}
            for entity in self.scopes.by_id.values():
                if entity.is_alias or entity.is_template:
                    continue
                if not entity.node.get("completeDefinition"):
                    continue
                if entity.scope.dependent:
                    continue
                try:
                    self._by_path.setdefault(self._path(entity), []).append(entity)
                except Unresolved:
                    continue
        yield from self._by_path.get(name, ())

    _by_path: dict[str, list[Entity]] | None = None

    def _specialize(
        self, found: Entity | Scope, args: tuple[str, ...], scope: Scope
    ) -> Any:
        if not isinstance(found, Entity) or not found.is_template:
            raise Unresolved
        if found.kind == "TypeAliasTemplateDecl":
            return self._alias_template(found, args)
        path = "::".join((*found.scope.path, str(found.node.get("name"))))
        matches: dict[tuple[str, ...], Entity] = {}
        for special in self.scopes.specializations.get(path, ()):
            try:
                known = self.arguments(special)
            except Unresolved:
                continue
            if known[: len(args)] == args:
                matches.setdefault(known, special)
        if args in matches:
            return matches[args]
        if len(matches) != 1:
            # Two candidates differ in an argument the text left to a default.
            matches = {
                known: special
                for known, special in matches.items()
                if known == self._with_defaults(found, args, len(known))
            }
        if len(matches) != 1:
            raise Unresolved
        return next(iter(matches.values()))

    def _parameters(self, template: Entity) -> list[dict[str, Any]]:
        return [
            child
            for child in ast_inner(template.node)
            if isinstance(child, dict)
            and str(child.get("kind", "")).endswith("ParmDecl")
        ]

    def _with_defaults(
        self, template: Entity, args: tuple[str, ...], count: int
    ) -> tuple[str, ...]:
        parameters = self._parameters(template)
        if len(parameters) != count:
            raise Unresolved
        known = list(args)
        for parameter_node in parameters[len(args) :]:
            if (literal := _literal_default(parameter_node)) is not None:
                known.append(literal)
                continue
            default = parameter_node.get("defaultArg")
            info = default.get("type") if isinstance(default, dict) else None
            if not isinstance(info, dict):
                raise Unresolved
            names = {
                str(p.get("name")): value
                for p, value in zip(parameters, known, strict=False)
            }
            known.append(
                self.argument_text(
                    self._parse(
                        str(info.get("qualType")),
                        template.scope,
                        template.position,
                        names,
                    )[0]
                )
            )
        return tuple(known)

    def _alias_template(self, found: Entity, args: tuple[str, ...]) -> RType:
        parameters = self._parameters(found)
        if len(parameters) != len(args) or any(
            p.get("isParameterPack") for p in parameters
        ):
            raise Unresolved
        for child in ast_inner(found.node):
            if isinstance(child, dict) and child.get("kind") == "TypeAliasDecl":
                if _attributes(child) - INERT_ATTRIBUTES:
                    break
                names = {
                    str(p.get("name")): value
                    for p, value in zip(parameters, args, strict=True)
                }
                text = str((child.get("type") or {}).get("qualType"))
                return self._parse(text, found.scope, found.position, names)[0]
        raise Unresolved

    def macro_attribute(self, name: str) -> str:
        """The convention the macro *name* spells: as the preprocessor defined
        it, or seen where Clang expanded it in an alias."""
        if self.defined_macros is None:
            self.defined_macros = stored_convention_macros(self.root)
        if name in self.defined_macros:
            return self.defined_macros[name]
        if self._macros is None:
            self._macros = {}
            for entity in self.scopes.by_id.values():
                if entity.is_alias:
                    self._collect_macros(entity.node)
        seen = self._macros.get(name, set())
        if len(seen) != 1:
            raise Unresolved
        convention = next(iter(seen))
        return "" if convention in self.default_conventions else convention

    def _collect_macros(self, node: dict[str, Any]) -> None:
        assert self._macros is not None
        for child in _type_children(node):
            if child.get("kind") == "MacroQualifiedType":
                proto = child
                while proto.get("kind") != "FunctionProtoType":
                    inner = _type_children(proto)
                    if not inner:
                        break
                    proto = inner[-1]
                self._macros.setdefault(str(child.get("macroName")), set()).add(
                    str(proto.get("cc") or "cdecl")
                )
            self._collect_macros(child)


def _enum_shape(node: dict[str, Any]) -> str:
    """An unnamed enum by its size: another enumerator leaves the type alone."""
    if _attributes(node) - INERT_ATTRIBUTES:
        raise Unresolved
    fixed = node.get("fixedUnderlyingType")
    if isinstance(fixed, dict):
        return f"enum:{fixed.get('desugaredQualType') or fixed.get('qualType')}"
    following = 0
    values = [0]
    for child in ast_inner(node):
        if not isinstance(child, dict) or child.get("kind") != "EnumConstantDecl":
            continue
        written = [c for c in ast_inner(child) if isinstance(c, dict) and c.get("kind")]
        if written:
            try:
                following = int(written[0]["value"])
            except (KeyError, ValueError) as exc:
                raise Unresolved from exc
        values.append(following)
        following += 1
    low, high = min(values), max(values)
    narrow = high < 1 << 31 if low < 0 else high < 1 << 32
    return "enum[32]" if narrow and low >= -(1 << 31) else "enum[64]"


def _literal_default(parameter_node: dict[str, Any]) -> str | None:
    """The value of a non-type parameter's default written as a literal."""
    if parameter_node.get("kind") != "NonTypeTemplateParmDecl":
        return None
    node, sign = parameter_node, ""
    while True:
        kind = node.get("kind")
        if kind in ("IntegerLiteral", "CXXBoolLiteralExpr"):
            return sign + str(int(node.get("value", 0)))
        if kind == "UnaryOperator":
            if node.get("opcode") != "-" or sign:
                raise Unresolved
            sign = "-"
        elif kind not in (
            "NonTypeTemplateParmDecl",
            "TemplateArgument",
            "ImplicitCastExpr",
            "ConstantExpr",
        ):
            raise Unresolved
        children = [child for child in ast_inner(node) if isinstance(child, dict)]
        if len(children) != 1:
            raise Unresolved
        node = children[0]


def _added_qualifiers(written: str, alias: Entity) -> list[str]:
    """The qualifiers written around an alias that is the whole slot."""
    words = written.split()
    kept = [w for w in words if w in ("const", "volatile")]
    rest = "".join(w for w in words if w not in ("const", "volatile", "typename"))
    if rest.rsplit("::", 1)[-1] != alias.node.get("name"):
        raise Unresolved
    return kept


def _fields(
    scopes: TypeScopes, record: dict[str, Any], depth: int = 0
) -> Iterator[tuple[dict[str, Any], Scope, dict[str, Any] | None]]:
    """The named fields, those of unnamed members included, each with the last
    class or enum without a name declared before it."""
    scope = scopes.record_scopes.get(str(record.get("id")))
    if scope is None or depth > 16:
        return
    unnamed: dict[str, Any] | None = None
    for child in ast_inner(record):
        if not isinstance(child, dict):
            continue
        if child.get("kind") in ("CXXRecordDecl", "RecordDecl", "EnumDecl"):
            if not child.get("name"):
                unnamed = child
        elif child.get("kind") == "FieldDecl":
            if child.get("name"):
                yield child, scope, unnamed
            elif child.get("isImplicit") and unnamed is not None:
                yield from _fields(scopes, unnamed, depth + 1)


def resolved_slot_types(
    root: dict[str, Any],
    functions: Iterable[Any],
    variables: Iterable[Any],
    records: Iterable[tuple[Any, str]],
    aliases: Iterable[Any],
    foreign: Callable[[str], bool],
    default_convention: str = "",
    *,
    target_triple: str | None = None,
) -> dict[str, str]:
    """The table ``AbiSnapshot.resolved_slot_types`` stores. The entries are the
    parser's walked declarations, with the parser's own spelling of each
    specialization in *records* (empty for an ordinary record); *foreign* names
    files the library does not own."""
    resolver = _Resolver(root, default_convention)
    scopes = resolver.scopes
    table: dict[str, str] = {}
    conflicts: set[str] = set()

    def record(
        key: str,
        node: Any,
        info: Any,
        scope: Scope,
        *,
        adjust: bool = False,
        unnamed: dict[str, Any] | None = None,
    ) -> None:
        try:
            if unnamed is None:
                rtype = resolver.slot(info, scope, scopes.positions[id(node)])
            else:
                rtype = resolver.member(node, scope, unnamed)
        except (Unresolved, RecursionError):
            conflicts.add(key)
            return
        text = render(parameter(rtype) if adjust else rtype)
        if table.setdefault(key, text) != text:
            conflicts.add(key)

    darwin = is_darwin_target(target_triple)

    def linker_name(node: dict[str, Any]) -> str:
        symbol = undecorated_symbol(node) if darwin else node.get("mangledName")
        return str(symbol or node.get("name") or "")

    for entry in functions:
        node = entry.node
        symbol = linker_name(node)
        scope = scopes.member_scopes.get(id(node))
        if not symbol or scope is None or entry.in_template or foreign(entry.file):
            continue
        returned = split_return(node.get("type"))
        if returned is not None:
            record(slot_key(RETURN_SLOT, symbol), node, returned, scope)
        parameters = [
            child
            for child in ast_inner(node)
            if isinstance(child, dict) and child.get("kind") == "ParmVarDecl"
        ]
        for i, child in enumerate(parameters):
            key = slot_key(parameter_slot(i), symbol)
            record(key, node, child.get("type"), scope, adjust=True)
    for entry in variables:
        node = entry.node
        symbol = linker_name(node)
        scope = scopes.member_scopes.get(id(node))
        if (
            symbol
            and scope is not None
            and not (entry.in_template or foreign(entry.file))
        ):
            record(slot_key(VARIABLE_SLOT, symbol), node, node.get("type"), scope)
    for entry, spelling in records:
        entity = scopes.by_id.get(str(entry.node.get("id")))
        if (
            entity is None
            or entry.in_template
            or foreign(entry.file)
            or not entry.node.get("completeDefinition")
        ):
            continue
        try:
            owner = (
                "::".join((*entry.scope, spelling))
                if spelling
                else resolver.record_name(entity)
            )
        except Unresolved:
            continue
        for child, scope, unnamed in _fields(scopes, entry.node):
            key = slot_key(FIELD_SLOT, owner, str(child["name"]))
            record(key, child, child.get("type"), scope, unnamed=unnamed)
    for entry in aliases:
        entity = scopes.by_id.get(str(entry.node.get("id")))
        if entity is None or entry.in_template or foreign(entry.file):
            continue
        name = "::".join((*entry.scope, str(entry.node.get("name"))))
        if tag := own_tag(entry.node, scopes.by_id):
            table.setdefault(slot_key(TAG_SLOT, name), tag)
        key = slot_key(TYPEDEF_SLOT, name)
        aligned = alias_alignment_bits(entry.node, INERT_ATTRIBUTES)
        if aligned is not None:
            conflicts.add(key)
            key, text = key.replace(TYPEDEF_SLOT, ALIGNMENT_SLOT, 1), str(aligned)
        else:
            try:
                text = render(resolver.alias(entity))
            except (Unresolved, RecursionError):
                conflicts.add(key)
                continue
        if table.setdefault(key, text) != text:
            conflicts.add(key)
    return {key: text for key, text in table.items() if key not in conflicts}
