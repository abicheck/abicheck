# SPDX-License-Identifier: Apache-2.0
"""The canonical C++ type of a spelling in a Clang AST.

A header may write one type in many ways: through an alias, or with a default
template argument given or left out. :class:`CanonicalTypes` gives each of them
one text (:mod:`abicheck.model.canonical_type_spelling`). It reads types from the
AST's type nodes where Clang writes them (aliases, the arguments of a
specialization) and from the written text elsewhere, with names resolved by
:mod:`.canonical_scopes`.

An omitted argument is evaluated from the template's own default. When that
default is outside this grammar, the specialization is still known if exactly
one of the template's specializations has the arguments that are known: naming a
specialization declares it, so the AST lists every one.

:class:`~.canonical_scopes.Unproven` means that no text can be given. That
covers an alias with an attribute: ``aligned`` or ``may_alias`` make it differ
from the type it names.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from ....model.canonical_type_spelling import (
    ARITHMETIC_WORDS,
    adjusted_parameter,
    arithmetic_name,
    qualified_spelling,
    reference_to,
)
from .ast_inner import ast_inner
from .canonical_scopes import Entity, Scope, ScopeIndex, Unproven

__all__ = ["CanonicalTypes"]

_TOKEN = re.compile(r"\s*(::|\.\.\.|&&|[A-Za-z_]\w*|\d+[uUlL]*|[-<>,*&()\[\]])")
_CV = frozenset({"const", "volatile"})
_SKIPPED = frozenset({"struct", "class", "union", "enum", "typename", "template"})
_SUGAR = frozenset(
    {
        "ElaboratedType",
        "TypedefType",
        "UsingType",
        "ParenType",
        "SubstTemplateTypeParmType",
        "TemplateSpecializationType",
    }
)
#: Attributes of an alias that leave its type as it is.
_INERT_ATTRIBUTES = frozenset(
    {"DeprecatedAttr", "UnusedAttr", "AvailabilityAttr", "NoDebugAttr"}
)
_PARAMETERS = {
    "TemplateTypeParmDecl": "type",
    "NonTypeTemplateParmDecl": "value",
    "TemplateTemplateParmDecl": "template",
}
_MAX_DEPTH = 48
#: A position after every declaration.
_ANYWHERE = 1 << 61


class _Type(NamedTuple):
    text: str
    #: The scope of its members, for an unqualified class or enumeration.
    entity: Entity | None = None
    specialization: str | None = None


class _Parameter(NamedTuple):
    kind: str
    name: str
    pack: bool
    default: dict[str, Any] | None
    #: The type of a value, as written and without its aliases.
    written: str
    spelled: str

    def bound(self, env: Mapping[str, str]) -> _Parameter:
        """The parameter when its type is an earlier parameter: ``T V``."""
        known = env.get(self.written)
        return self if known is None else self._replace(spelled=known)


_Env = Mapping[str, str]
_NO_ENV: _Env = {}


def has_flag(node: Mapping[str, Any], key: str) -> bool:
    """A property that Clang's JSON states only when it holds: ``variadic``,
    ``isVirtual`` and ``isParameterPack`` are left out when false."""
    return node.get(key) is True


def _throws_nothing(node: Mapping[str, Any]) -> bool:
    """The value of a function type's ``noexcept``: its condition can be false."""
    if type(value := node.get("conditionEvaluatesTo")) is bool:
        return value
    written = str((node.get("type") or {}).get("qualType") or "")
    if "noexcept(" in written or not written.endswith("noexcept"):
        raise Unproven
    return True


class CanonicalTypes:
    def __init__(self, root: dict[str, Any]) -> None:
        self._aliases: dict[int, _Type | None] = {}
        self._arguments: dict[str, tuple[str, ...] | None] = {}
        #: Template -> how many specializations it had, and their IDs.
        self._declared: dict[int, tuple[int, dict[tuple[str, ...] | None, str]]] = {}
        self._instances: dict[str, Scope] = {}
        self._parameters: dict[int, list[_Parameter]] = {}
        self._base_scopes: dict[tuple[str, int], Scope] = {}
        self._memo: dict[tuple[str, int, int], str | None] = {}
        self._depth = 0
        self.index = ScopeIndex(root, self._base_scope)

    def spelling(self, written: str, scope: Scope, position: int) -> str | None:
        """The canonical text of *written*, used in *scope* at *position*."""
        key = (written, id(scope), position)
        if key not in self._memo:
            try:
                self._memo[key] = self._written(written, scope, position, _NO_ENV).text
            except (Unproven, IndexError, RecursionError):
                self._memo[key] = None
        return self._memo[key]

    def _written(self, text: str, scope: Scope, position: int, env: _Env) -> _Type:
        self._depth += 1
        try:
            if self._depth > _MAX_DEPTH:
                raise Unproven
            parser = _Parser(self, text, scope, position, env)
            found = parser.type_id()
            parser.expect("")
            return found
        finally:
            self._depth -= 1

    # -- types that Clang writes as nodes

    def node(self, node: dict[str, Any]) -> _Type:
        kind = str(node.get("kind"))
        if node.get("isDependent"):
            raise Unproven
        children = [
            c
            for c in ast_inner(node)
            if isinstance(c, dict) and str(c.get("kind")).endswith("Type")
        ]
        if kind == "BuiltinType":
            words = str((node.get("type") or {}).get("qualType") or "").split()
            if not words:
                raise Unproven
            if not ARITHMETIC_WORDS.issuperset(words):
                return _Type(" ".join(words))
            return _Type(arithmetic_name(words))
        if kind in ("RecordType", "EnumType"):
            return self.declared(str((node.get("decl") or {}).get("id")))
        if kind == "FunctionProtoType":
            return _Type(self._function(node, [self.node(c).text for c in children]))
        if len(children) != 1:
            raise Unproven
        if kind == "TypedefType":
            alias = self.index.entities.get(str((node.get("decl") or {}).get("id")))
            if alias is None:
                raise Unproven
            return self.alias(alias)
        inner = self.node(children[0])
        if kind in _SUGAR:
            return inner
        if kind == "QualType":
            qualifiers = str(node.get("qualifiers") or "").split()
            if not _CV.issuperset(qualifiers) or inner.text.endswith("]"):
                raise Unproven
            return _Type(qualified_spelling(inner.text, qualifiers))
        if kind == "PointerType":
            return _Type(inner.text + "*")
        if kind in ("LValueReferenceType", "RValueReferenceType"):
            return _Type(reference_to(inner.text, "&" if kind[0] == "L" else "&&"))
        if kind == "ConstantArrayType" and type(node.get("size")) is int:
            return _Type(f"{inner.text}[{node['size']}]")
        raise Unproven

    @staticmethod
    def _function(node: dict[str, Any], types: list[str]) -> str:
        if node.get("cc") != "cdecl" or not types:
            raise Unproven
        suffix = "".join(f" {q}" for q in ("const", "volatile") if node.get(q))
        suffix += {"&": " &", "&&": " &&"}.get(str(node.get("refQualifier")), "")
        specification = node.get("exceptionSpec")
        if specification not in (None, "noexcept"):
            raise Unproven
        if specification and _throws_nothing(node):
            suffix += " noexcept"
        return function_text(
            types[0], types[1:], has_flag(node, "variadic"), suffix.strip()
        )

    def declared(self, decl_id: str) -> _Type:
        """The class or enumeration with this declaration ID."""
        if (known := self.index.specializations.get(decl_id)) is not None:
            template, node = known
            arguments = self._specialization_arguments(decl_id, template, node)
            if arguments is None:
                raise Unproven
            return _Type(
                template_text(self._path(template), arguments),
                template,
                decl_id,
            )
        entity = self.index.entities.get(decl_id)
        if entity is None or entity.kind not in ("record", "enum"):
            raise Unproven
        return _Type(self._path(entity), entity)

    @staticmethod
    def _path(entity: Entity) -> str:
        if entity.scope.path is None:
            raise Unproven
        return entity.scope.path + entity.name

    def alias(self, entity: Entity) -> _Type:
        key = id(entity)
        if key not in self._aliases:
            self._aliases[key] = None
            children = [c for c in ast_inner(entity.node) if isinstance(c, dict)]
            types = [c for c in children if str(c.get("kind")).endswith("Type")]
            altered = any(
                str(c.get("kind")).endswith("Attr")
                and c.get("kind") not in _INERT_ATTRIBUTES
                for c in children
            )
            if len(types) == 1 and not altered:
                try:
                    self._aliases[key] = self.node(types[0])
                except Unproven:
                    pass
        found = self._aliases[key]
        if found is None:
            raise Unproven
        return found

    # -- template arguments

    def parameters(self, template: Entity) -> list[_Parameter]:
        if (known := self._parameters.get(id(template))) is not None:
            return known
        rows: list[_Parameter] = []
        for declaration in template.declarations:
            found = []
            for child in ast_inner(declaration):
                if not isinstance(child, dict) or child.get("kind") not in _PARAMETERS:
                    continue
                info = child.get("type") or {}
                default = next(
                    (
                        c
                        for c in ast_inner(child)
                        if isinstance(c, dict) and c.get("kind") == "TemplateArgument"
                    ),
                    None,
                )
                found.append(
                    _Parameter(
                        _PARAMETERS[str(child["kind"])],
                        str(child.get("name") or ""),
                        has_flag(child, "isParameterPack"),
                        default,
                        str(info.get("qualType") or "").removeprefix("const "),
                        str(
                            info.get("desugaredQualType") or info.get("qualType") or ""
                        ),
                    )
                )
            if rows and len(rows) != len(found):
                raise Unproven
            # A default can be on any declaration. Its text uses the parameter
            # names of the declaration it is on.
            rows = [
                new if new.default is not None else old
                for old, new in zip(rows or found, found, strict=True)
            ]
        self._parameters[id(template)] = rows
        return rows

    def _specialization_arguments(
        self, decl_id: str, template: Entity, node: dict[str, Any]
    ) -> tuple[str, ...] | None:
        if decl_id not in self._arguments:
            self._arguments[decl_id] = None
            children = [
                c
                for c in ast_inner(node)
                if isinstance(c, dict) and c.get("kind") == "TemplateArgument"
            ]
            try:
                parameters = self.parameters(template)
                if len(children) == len(parameters):
                    env: dict[str, str] = {}
                    for child, parameter in zip(children, parameters, strict=True):
                        env[parameter.name or f"({len(env)})"] = self._argument(
                            child, parameter.bound(env)
                        )
                    self._arguments[decl_id] = tuple(env.values())
            except Unproven:
                pass
        return self._arguments[decl_id]

    def _argument(self, node: dict[str, Any], parameter: _Parameter) -> str:
        if node.get("isPack"):
            return pack_text([self._argument(c, parameter) for c in ast_inner(node)])
        if "value" in node:
            return value_text(node["value"], parameter)
        types = [c for c in ast_inner(node) if isinstance(c, dict)]
        if "type" in node and len(types) == 1:
            return self.node(types[0]).text
        raise Unproven

    def _default(
        self, parameter: _Parameter, template: Entity, env: _Env
    ) -> str | None:
        """The value of an omitted argument, or ``None`` when it is not read."""
        node = parameter.default
        if node is None:
            raise Unproven
        parameter = parameter.bound(env)
        if parameter.kind == "type":
            written = str((node.get("type") or {}).get("qualType") or "")
            try:
                return self._written(
                    written, template.scope, template.position, env
                ).text
            except (Unproven, IndexError):
                return None
        expression: Any = next(iter(ast_inner(node)), None)
        while isinstance(expression, dict):
            if "value" in expression:
                try:
                    return value_text(expression["value"], parameter)
                except Unproven:
                    return None
            reference = expression.get("referencedDecl") or {}
            if (name := str(reference.get("name"))) in env:
                return env[name]
            if reference.get("kind") == "EnumConstantDecl":
                return self._enumerator(reference)
            if expression.get("kind") not in ("ImplicitCastExpr", "ConstantExpr"):
                return None
            expression = next(iter(ast_inner(expression)), None)
        return None

    def _enumerator(self, reference: dict[str, Any]) -> str | None:
        written = str((reference.get("type") or {}).get("qualType") or "")
        try:
            found = self._written(written, self.index.root, _ANYWHERE, _NO_ENV)
        except (Unproven, IndexError):
            return None
        if found.entity is None or found.entity.members is None:
            return None
        value = found.entity.members.enumerators.get(str(reference.get("name")))
        return None if value is None else str(value)

    def specialize(self, template: Entity, written: Sequence[str]) -> _Type:
        """*template* with the canonical arguments *written*, defaults added."""
        arguments, env = self._bound(template, written)
        if template.kind == "alias-template":
            return self._aliased(template, env)
        path = self._path(template)
        known = [a for a in arguments if a is not None]
        if len(known) == len(arguments):
            return _Type(
                template_text(path, known), template, self._declared_as(template, known)
            )
        matches = []
        for decl_id, node in list(template.specializations.items()):
            if node is None:
                raise Unproven
            given = self._specialization_arguments(decl_id, template, node)
            if given is None:
                raise Unproven
            if all(a is None or a == b for a, b in zip(arguments, given, strict=True)):
                matches.append((given, decl_id))
        if len({given for given, _ in matches}) != 1:
            raise Unproven
        given, decl_id = matches[0]
        return _Type(template_text(path, given), template, decl_id)

    def _bound(
        self, template: Entity, written: Sequence[str]
    ) -> tuple[list[str | None], dict[str, str]]:
        arguments: list[str | None] = []
        env: dict[str, str] = {}
        parameters = self.parameters(template)
        if len(written) > len(parameters) and not (parameters and parameters[-1].pack):
            raise Unproven
        for at, parameter in enumerate(parameters):
            value: str | None
            if parameter.pack:
                if at != len(parameters) - 1:
                    raise Unproven
                value = pack_text(written[at:])
            elif at < len(written):
                value = written[at]
            else:
                value = self._default(parameter, template, env)
            arguments.append(value)
            if value is not None and parameter.name and not parameter.pack:
                env[parameter.name] = value
        return arguments, env

    def _aliased(self, template: Entity, env: _Env) -> _Type:
        (declaration,) = template.declarations[:1]
        parameters = self.parameters(template)
        if len(env) != len(parameters):
            raise Unproven
        for child in ast_inner(declaration):
            if isinstance(child, dict) and child.get("kind") == "TypeAliasDecl":
                if any(
                    str(c.get("kind")).endswith("Attr")
                    and c.get("kind") not in _INERT_ATTRIBUTES
                    for c in ast_inner(child)
                    if isinstance(c, dict)
                ):
                    break
                written = str((child.get("type") or {}).get("qualType") or "")
                return self._written(written, template.scope, template.position, env)
        raise Unproven

    def _declared_as(self, template: Entity, arguments: Sequence[str]) -> str | None:
        """The declaration ID of a specialization, which a member lookup needs."""
        count = len(template.specializations)
        known = self._declared.get(id(template))
        if known is None or known[0] != count:
            found: dict[tuple[str, ...] | None, str] = {}
            for decl_id, node in list(template.specializations.items()):
                if node is not None:
                    given = self._specialization_arguments(decl_id, template, node)
                    found.setdefault(given, decl_id)
            known = self._declared[id(template)] = count, found
        return known[1].get(tuple(arguments))

    # -- scopes of classes

    def members(self, found: _Type) -> Scope:
        """The scope that ``found::`` looks a name up in."""
        entity, decl_id = found.entity, found.specialization
        if entity is None:
            raise Unproven
        if entity.kind != "template":
            if entity.members is None:
                raise Unproven
            return entity.members
        if decl_id is None:
            raise Unproven
        if decl_id not in self._instances:
            _, node = self.index.specializations[decl_id]
            if node.get("completeDefinition") is not True:
                raise Unproven
            self._instances[decl_id] = self.index.class_scope(
                node, f"{found.text}::", entity.scope, _ANYWHERE
            )
        return self._instances[decl_id]

    def _base_scope(self, written: str, scope: Scope, position: int) -> Scope:
        key = (written, id(scope))
        if key not in self._base_scopes:
            self._base_scopes[key] = self.members(
                self._written(written, scope, position + 1, _NO_ENV)
            )
        return self._base_scopes[key]


def template_text(path: str, arguments: Sequence[str]) -> str:
    return f"{path}<{', '.join(arguments)}>"


def pack_text(elements: Sequence[str]) -> str:
    return "{" + ", ".join(elements) + "}"


def function_text(
    result: str, parameters: Sequence[str], variadic: bool, suffix: str
) -> str:
    written = [adjusted_parameter(p) for p in parameters] + ["..."] * variadic
    return f"({result})({'; '.join(written)}){suffix}"


def value_text(value: Any, parameter: _Parameter) -> str:
    """One text for a constant argument, whatever Clang's sign extension."""
    spelled = parameter.spelled
    if spelled == "bool":
        return str(int(str(value) not in ("0", "False")))
    if parameter.kind != "value" or "auto" in spelled or "-parameter-" in spelled:
        raise Unproven
    if not re.fullmatch(r"-?\d+", str(value)):
        raise Unproven
    number = int(value)
    if number < 0 and "unsigned" in spelled:
        bits = {"char": 8, "short": 16, "long": 64}
        width = next((b for word, b in bits.items() if word in spelled), 32)
        number &= (1 << width) - 1
    return str(number)


class _Parser:
    """A type as Clang prints it."""

    def __init__(
        self,
        types: CanonicalTypes,
        text: str,
        scope: Scope,
        position: int,
        env: _Env,
    ) -> None:
        self.types = types
        self.scope = scope
        self.position = position
        self.env = env
        self.at = 0
        self.tokens: list[str] = []
        offset, text = 0, text.rstrip()
        while offset < len(text):
            match = _TOKEN.match(text, offset)
            if match is None:
                raise Unproven
            self.tokens.append(match[1])
            offset = match.end()
        self.tokens.append("")

    @property
    def token(self) -> str:
        return self.tokens[self.at]

    def take(self) -> str:
        self.at += 1
        return self.tokens[self.at - 1]

    def expect(self, token: str) -> None:
        if self.take() != token:
            raise Unproven

    def _skip_keywords(self, qualifiers: set[str]) -> None:
        while self.token in _CV or self.token in _SKIPPED:
            word = self.take()
            if word in _CV:
                qualifiers.add(word)

    def type_id(self) -> _Type:
        qualifiers: set[str] = set()
        self._skip_keywords(qualifiers)
        words: list[str] = []
        while self.token in ARITHMETIC_WORDS:
            words.append(self.take())
            self._skip_keywords(qualifiers)
        base = _Type(arithmetic_name(words)) if words else self.named()
        self._skip_keywords(qualifiers)
        if qualifiers:
            if base.text.endswith("]"):
                raise Unproven
            base = _Type(qualified_spelling(base.text, qualifiers))
        return self._declarator(base)

    def _declarator(self, base: _Type) -> _Type:
        while self.token in ("*", "&", "&&"):
            sigil = self.take()
            if sigil == "*":
                qualifiers: set[str] = set()
                while self.token in _CV:
                    qualifiers.add(self.take())
                base = _Type(qualified_spelling(base.text + "*", qualifiers))
            else:
                base = _Type(reference_to(base.text, sigil))
        group: int | None = None
        if self.token == "(" and self.tokens[self.at + 1] in ("*", "&", "&&"):
            group = self.at + 1
            depth = 0
            while True:
                token = self.take()
                if token == "":
                    raise Unproven
                depth += (token == "(") - (token == ")")
                if depth == 0:
                    break
        base = self._suffixes(base)
        if group is None:
            return base
        end, self.at = self.at, group
        base = self._declarator(base)
        self.expect(")")
        self.at = end
        return base

    def _suffixes(self, base: _Type) -> _Type:
        if self.token == "[":
            bounds = []
            while self.token == "[":
                self.take()
                bound = self.take()
                if not bound.isdigit():
                    raise Unproven
                self.expect("]")
                bounds.append(f"[{bound}]")
            return _Type(base.text + "".join(reversed(bounds)))
        if self.token != "(":
            return base
        self.take()
        parameters: list[str] = []
        variadic = False
        while self.token != ")":
            if self.token == "...":
                self.take()
                variadic = True
                break
            parameters.append(self.type_id().text)
            if self.token != ")":
                self.expect(",")
        self.expect(")")
        if parameters == ["void"]:
            parameters = []
        suffix = []
        while self.token in (*_CV, "&", "&&", "noexcept"):
            suffix.append(self.take())
        return _Type(function_text(base.text, parameters, variadic, " ".join(suffix)))

    # -- names

    def named(self) -> _Type:
        index = self.types.index
        rooted = self.token == "::"
        if rooted:
            self.take()
        name = self.take()
        if not name.isidentifier():
            raise Unproven
        if not rooted and name in self.env and self.token not in ("<", "::"):
            return _Type(self.env[name])
        entity = (
            index.qualified(name, index.root)
            if rooted
            else index.unqualified(name, self.scope, self.position)
        )
        while True:
            found = self._type_of(entity)
            if self.token != "::":
                if found is None:
                    raise Unproven
                return found
            self.take()
            if self.token == "template":
                self.take()
            name = self.take()
            members = (
                entity.members if entity.kind == "namespace" else None
            ) or self.types.members(found or _Type(""))
            entity = index.qualified(name, members)

    def _type_of(self, entity: Entity) -> _Type | None:
        if entity.kind == "namespace":
            return None
        if entity.kind in ("template", "alias-template"):
            if self.token != "<":
                raise Unproven
            return self.types.specialize(entity, self._arguments(entity))
        if entity.kind == "alias":
            return self.types.alias(entity)
        return _Type(self.types._path(entity), entity)

    def _arguments(self, template: Entity) -> list[str]:
        self.expect("<")
        parameters = self.types.parameters(template)
        found: list[str] = []
        while self.token != ">":
            if not parameters:
                raise Unproven
            parameter = parameters[min(len(found), len(parameters) - 1)]
            if parameter.kind == "type":
                found.append(self.type_id().text)
            elif parameter.kind == "value":
                names = [p.name for p in parameters if not p.pack]
                env = dict(zip(names, found, strict=False))
                found.append(self._value(parameter.bound(env)))
            else:
                raise Unproven
            if self.token != ">":
                self.expect(",")
        self.take()
        return found

    def _value(self, parameter: _Parameter) -> str:
        if self.token == "(":
            # An enumeration value without an enumerator: ``(ns::E)5``.
            self.take()
            self.type_id()
            self.expect(")")
        sign = self.take() if self.token == "-" else ""
        if self.token[:1].isdigit():
            return value_text(sign + self.take().rstrip("uUlL"), parameter)
        if sign:
            raise Unproven
        if self.token in ("true", "false"):
            return value_text(int(self.take() == "true"), parameter)
        if self.token in self.env and self.tokens[self.at + 1] in (",", ">"):
            return self.env[self.take()]
        return self._enumerator(parameter)

    def _enumerator(self, parameter: _Parameter) -> str:
        end = self.at
        while self.tokens[end] not in (",", ">", ""):
            end += 1
        *qualifier, leaf = self.tokens[self.at : end]
        index = self.types.index
        value: int | None = None
        if not qualifier:
            scope: Scope | None = self.scope
            while scope is not None and value is None:
                value = index.enumerator(leaf, scope)
                scope = scope.parent
        else:
            value = index.enumerator(leaf, self._qualifier_scope(qualifier))
        if value is None:
            raise Unproven
        self.at = end
        return value_text(value, parameter)

    def _qualifier_scope(self, qualifier: list[str]) -> Scope:
        """The scope before ``::leaf``: a namespace, a class or an enumeration."""
        index = self.types.index
        parts = [t for t in qualifier if t != "::"]
        if not all(p.isidentifier() for p in parts):
            raise Unproven
        rooted = qualifier[0] == "::"
        scope = index.root
        for at, part in enumerate(parts):
            entity = (
                index.qualified(part, scope)
                if at or rooted
                else index.unqualified(part, self.scope, self.position)
            )
            if entity.kind == "alias":
                scope = self.types.members(self.types.alias(entity))
            elif entity.members is not None:
                scope = entity.members
            else:
                raise Unproven
        return scope
