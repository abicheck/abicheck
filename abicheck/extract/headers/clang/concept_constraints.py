# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""C++20 concepts and template constraints of the public headers (L2, clang).

``AbiSnapshot.cxx_concept_constraints`` maps a subject to its constraint,
encoded as a conjunctive atom set (``model/concept_constraint.py``, the same
encoding and direction rule the L4 source lane uses):

* ``concept <qualified name>`` -- a ``ConceptDecl``'s constraint-expression;
* ``template <qualified name>`` (class, alias or variable template) or
  ``template <qualified name>(<function type>)`` (function template) -- the
  conjunction of every type-constraint (``template <C T>``), requires-clause
  and trailing requires-clause on the template; an unconstrained template is
  recorded with the empty set, so a requires-clause added later reads as a
  tightening.
* ``lambda <qualified alias>`` -- the associated constraints of the primary
  explicit-object call template of a direct namespace-scope closure alias.

An atom is the structural, template-parameter-rename-stable serialization of
one conjunct (``FunctionConstraintIndex.serialize``), hashed. A requirement of
a ``requires (params) { r1; r2; }`` expression is one atom each. A concept-id
in a *template's* constraint is kept symbolic -- ``ref:<concept>@<args>`` --
so the comparison (``compare/concept_constraints.py``) can expand it through
each side's own concept table: a concept renamed with the same body leaves
the template's expanded constraint unchanged, and a concept whose body
changed is reported once, on the concept.

Only declarations in a header the run classified as public are recorded.
Without a declared public set nothing can be classified, so the collector
returns ``None`` (not modelled) rather than an empty -- "no constraints" --
table.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from ....model import ScopeOrigin
from ....model.concept_constraint import (
    ASSERTION_INVENTORY,
    ASSERTION_KEY_PREFIX,
    CONCEPT_KEY_PREFIX,
    LAMBDA_KEY_PREFIX,
    MEMBER_KEY_PREFIX,
    OVERLOAD_KEY_PREFIX,
    REF_ATOM_PREFIX,
    TEMPLATE_KEY_PREFIX,
    constraint_digest as _digest,
    encode_bound_atom,
    encode_conjunctive,
    encode_dependent_atom,
    encode_fold_atom,
    encode_parameter_atom,
    normalize_written_constraint_key,
)
from ....model.identity import canonicalize_type_param_references
from ...declaration_provenance import classify_origin, header_from_location
from .ast_inner import ast_inner
from .constraints import FunctionConstraintIndex, requirement_parameter_positions
from .context import is_builtin_file, node_file
from .dependent_references import dependent_references
from .lambda_aliases import direct_lambda_record, primary_lambda_call_operator
from .lambda_pack_folds import normalize_pack_folds
from .source_spans import source_span_reader
from .static_assertions import assertion_predicate

__all__ = [
    "collect_cxx_concept_constraints",
    "concept_constraint_entries",
    "public_concept_constraints",
]


_SCOPE_KINDS = frozenset({"NamespaceDecl", "CXXRecordDecl"})
_TRANSPARENT_KINDS = frozenset({"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"})
_NAMESPACE_CONTAINERS = _TRANSPARENT_KINDS | {"NamespaceDecl"}
_FUNCTION_KINDS = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXConversionDecl",
        "CXXDestructorDecl",
    }
)
_TEMPLATE_PATTERNS = {
    "FunctionTemplateDecl": _FUNCTION_KINDS,
    "ClassTemplateDecl": frozenset({"CXXRecordDecl"}),
    "TypeAliasTemplateDecl": frozenset({"TypeAliasDecl"}),
    "VarTemplateDecl": frozenset({"VarDecl"}),
}
_TEMPLATE_PARAM_KINDS = frozenset(
    {"TemplateTypeParmDecl", "NonTypeTemplateParmDecl", "TemplateTemplateParmDecl"}
)
_PARTIAL_SPECIALIZATIONS = frozenset(
    {"ClassTemplatePartialSpecializationDecl", "VarTemplatePartialSpecializationDecl"}
)


def _is_template_parameter_pack(node: dict[str, Any]) -> bool:
    """Clang's JSON dumper emits isParameterPack only for template packs."""
    return node.get("isParameterPack") is True


def _is_expression(node: Any) -> bool:
    kind = node.get("kind", "") if isinstance(node, dict) else ""
    return kind.endswith(("Expr", "Operator"))


def _node_line(node: dict[str, Any]) -> int | None:
    loc = node.get("loc")
    if not isinstance(loc, dict):
        return None
    for part in (loc, loc.get("expansionLoc"), loc.get("spellingLoc")):
        if isinstance(part, dict) and isinstance(part.get("line"), int):
            return int(part["line"])
    return None


#: A type-constraint before ``auto`` (``std::integral auto``,
#: ``std::convertible_to<int> auto``), not a cv-qualifier.
_AUTO_CONSTRAINT = re.compile(
    r"(?<![\w:])(?!const\b|volatile\b)(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*"
    r"(?:<[^()]*?>)?\s+(?=auto\b)"
)


def _without_auto_constraints(spelled: str) -> str:
    """*spelled* with every type-constraint on an ``auto`` placeholder removed."""
    return _AUTO_CONSTRAINT.sub("", spelled)


def _type_param_names(children: list[Any]) -> tuple[str, ...]:
    return tuple(
        str(c.get("name") or "")
        for c in children
        if isinstance(c, dict) and c.get("kind") in _TEMPLATE_PARAM_KINDS
    )


_MIRRORED = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}


def _integer_constant(node: dict[str, Any]) -> int | None:
    while node.get("kind") in {"ImplicitCastExpr", "ParenExpr"}:
        inner = [c for c in ast_inner(node) if isinstance(c, dict)]
        if len(inner) != 1:
            return None
        node = inner[0]
    value = node.get("value") if node.get("kind") == "IntegerLiteral" else None
    return int(value) if isinstance(value, str) and value.isdigit() else None


def _integer_bound(
    expr: dict[str, Any], inner: list[dict[str, Any]]
) -> tuple[dict[str, Any], str, int] | None:
    """``(operand, opcode, constant)`` of ``operand <= constant`` or its mirror."""
    opcode = str(expr.get("opcode"))
    if expr.get("kind") != "BinaryOperator" or opcode not in _MIRRORED:
        return None
    if len(inner) != 2:
        return None
    left, right = (_integer_constant(side) for side in inner)
    if left is None and right is not None:
        return inner[0], opcode, right
    if right is None and left is not None:
        return inner[1], _MIRRORED[opcode], left
    return None


class _Collector:
    def __init__(self, root: dict[str, Any]) -> None:
        self._index = FunctionConstraintIndex(root)
        self._read_span = source_span_reader()
        #: ``(key, encoded constraint, declaring header)`` per declaration
        #: outside a compiler-builtin file, in walk order.
        self.entries: list[tuple[str, str, str]] = [(ASSERTION_INVENTORY, "1", "")]
        self._walk(root, (), "", namespace_scope=True, in_lambda=False)

    # -- traversal (pre-order, threading clang's sticky ``loc.file``) --------

    def _walk(
        self,
        node: Any,
        scope: tuple[str, ...],
        file: str,
        *,
        namespace_scope: bool,
        in_lambda: bool,
        parameters: tuple[str, ...] = (),
        parent: str = "",
        instantiated: bool = False,
    ) -> str:
        if not isinstance(node, dict):
            return file
        file = node_file(node, file)
        kind = node.get("kind")
        # Clang can repeat a lambda record outside its LambdaExpr. Closure
        # methods have no stable name here, so collect through the public alias.
        in_lambda = (
            in_lambda
            or kind == "LambdaExpr"
            or (
                kind == "CXXRecordDecl"
                and (node.get("definitionData") or {}).get("isLambda") is True
            )
        )
        children = ast_inner(node)
        names = (*parameters, *_type_param_names(children))
        instantiated |= (
            kind == "ClassTemplateSpecializationDecl" and parent == "ClassTemplateDecl"
        )
        pattern = (
            self._partial_name(node, children, names)
            if kind in _PARTIAL_SPECIALIZATIONS
            else None
        )
        if not in_lambda and not node.get("isImplicit"):
            self._declaration_constraints(
                node,
                children,
                scope,
                file,
                namespace_scope=namespace_scope,
                parameters=parameters,
                names=names,
                parent=parent,
                pattern=pattern,
                instantiated=instantiated,
            )
        child_scope = self._child_scope(node, scope, names, pattern)
        for child in children:
            file = self._walk(
                child,
                child_scope,
                file,
                namespace_scope=namespace_scope and kind in _NAMESPACE_CONTAINERS,
                in_lambda=in_lambda,
                parameters=names,
                parent=kind or "",
                instantiated=instantiated,
            )
        return file

    def _child_scope(
        self,
        node: dict[str, Any],
        scope: tuple[str, ...],
        names: tuple[str, ...],
        pattern: str | None,
    ) -> tuple[str, ...]:
        kind = node.get("kind")
        child_scope = scope
        if pattern:
            child_scope = (*scope, pattern)
        elif kind in _FUNCTION_KINDS:
            child_scope = (*scope, self._function_name(node, names))
        elif kind in _SCOPE_KINDS or kind in {
            "ClassTemplateDecl",
            "ClassTemplateSpecializationDecl",
        }:
            name = str(node.get("name") or "")
            if not name:
                child_scope = (*scope, "(anonymous)")
            elif kind == "CXXRecordDecl" and scope and scope[-1] == name:
                child_scope = scope  # a template's own pattern record
            else:
                child_scope = (*scope, name)
        return child_scope

    def _declaration_constraints(
        self,
        node: dict[str, Any],
        children: list[Any],
        scope: tuple[str, ...],
        file: str,
        *,
        namespace_scope: bool,
        parameters: tuple[str, ...],
        names: tuple[str, ...],
        parent: str,
        pattern: str | None,
        instantiated: bool,
    ) -> None:
        kind = node.get("kind", "")
        if kind == "ConceptDecl":
            self._concept(node, children, scope, file)
        elif kind in _TEMPLATE_PATTERNS:
            self._template(node, kind, children, scope, file, parameters)
        elif kind == "TypeAliasDecl" and namespace_scope:
            self._lambda_alias(node, scope, file)
        elif pattern and not instantiated:
            header = self._header(node, file)
            header_children = (
                self._before_declarator(node, children)
                if kind == "VarTemplatePartialSpecializationDecl"
                else children
            )
            value = self._associated_constraints(
                header_children, None, header=header, names=names
            )
            if header and value is not None:
                self._record(
                    TEMPLATE_KEY_PREFIX + "::".join((*scope, pattern)),
                    value,
                    header,
                )
        elif not instantiated and kind == "StaticAssertDecl":
            header = self._header(node, file)
            if (
                header
                and (
                    predicate := assertion_predicate(
                        node, names, header, self._index, self._read_span
                    )
                )
                is not None
            ):
                key = ASSERTION_KEY_PREFIX + ("::".join(scope) or "<global>")
                self._record(key, json.dumps(predicate, ensure_ascii=False), header)
        elif (
            not instantiated
            and parameters
            and kind in (_FUNCTION_KINDS - {"FunctionDecl"})
            and parent != "FunctionTemplateDecl"
        ):
            header = self._header(node, file)
            value = self._associated_constraints([], node, header=header, names=names)
            if header and value is not None:
                key = MEMBER_KEY_PREFIX + "::".join(
                    (*scope, self._function_name(node, names))
                )
                self._record(key, value, header)

    def _partial_name(
        self, node: dict[str, Any], children: list[Any], names: tuple[str, ...]
    ) -> str | None:
        args = []
        for child in children:
            if not isinstance(child, dict) or child.get("kind") != "TemplateArgument":
                continue
            arg = (child.get("type") or {}).get("qualType", child.get("value"))
            if arg is None:
                inner = ast_inner(child)
                if len(inner) == 1 and inner[0].get("kind") == "DeclRefExpr":
                    arg = (inner[0].get("referencedDecl") or {}).get("name")
            args.append(
                normalize_written_constraint_key(
                    canonicalize_type_param_references(str(arg), names)
                )
                if arg is not None
                else self._index.serialize(child, names)
            )
        name = node.get("name")
        return f"{name}<{', '.join(args)}>" if name and args else None

    @staticmethod
    def _before_declarator(node: dict[str, Any], children: list[Any]) -> list[Any]:
        """A variable partial specialization may also carry an initializer."""
        name = (node.get("loc") or {}).get("offset")
        if not isinstance(name, int):
            return [c for c in children if not _is_expression(c)]
        result = []
        for child in children:
            if not _is_expression(child):
                result.append(child)
                continue
            loc = (child.get("range") or {}).get("begin") or {}
            offset = (loc.get("expansionLoc") or loc).get("offset")
            if isinstance(offset, int) and offset < name:
                result.append(child)
        return result

    @staticmethod
    def _function_name(node: dict[str, Any], names: tuple[str, ...]) -> str:
        spelled = _without_auto_constraints(
            str((node.get("type") or {}).get("qualType", ""))
        )
        return f"{node.get('name', '')}({canonicalize_type_param_references(spelled, names)})"

    def _header(self, node: dict[str, Any], file: str) -> str:
        """The declaring header of *node* ("" for a builtin or unknown file)."""
        if not file or is_builtin_file(file):
            return ""
        line = _node_line(node)
        return header_from_location(f"{file}:{line}" if line else file) or ""

    def _record(self, key: str, value: str, header: str) -> None:
        self.entries.append((key, value, header))

    # -- concepts ------------------------------------------------------------

    def _concept(
        self,
        node: dict[str, Any],
        children: list[Any],
        scope: tuple[str, ...],
        file: str,
    ) -> None:
        header = self._header(node, file)
        if not header:
            return
        names = _type_param_names(children)
        exprs = [c for c in children if _is_expression(c)]
        atoms: list[str] = []
        for expr in exprs:
            atoms.extend(self._atoms(expr, names, header=header, symbolic_refs=False))
        name = "::".join((*scope, str(node.get("name") or "")))
        self._record(CONCEPT_KEY_PREFIX + name, encode_conjunctive(atoms), header)

    # -- templates -----------------------------------------------------------

    def _template(
        self,
        node: dict[str, Any],
        kind: str,
        children: list[Any],
        scope: tuple[str, ...],
        file: str,
        enclosing_parameters: tuple[str, ...],
    ) -> None:
        names = (*enclosing_parameters, *_type_param_names(children))
        pattern_kinds = _TEMPLATE_PATTERNS[kind]
        pattern = next(
            (
                c
                for c in children
                if isinstance(c, dict) and c.get("kind") in pattern_kinds
            ),
            None,
        )
        header = "" if pattern is None else self._header(node, node_file(pattern, file))
        if pattern is None or not header:
            return
        name = "::".join((*scope, str(node.get("name") or "")))
        method = None
        if kind == "FunctionTemplateDecl":
            method = pattern
            # The key is the template's identity, not its constraint: an
            # abbreviated template's ``std::integral auto`` parameter is
            # spelled ``auto`` here, so constraining it pairs with the
            # unconstrained ``auto`` and is compared as a tightening.
            name = "::".join((*scope, self._function_name(pattern, names)))
        value = self._associated_constraints(
            children,
            method,
            header=header,
            function_fold=method is not None,
            names=names,
        )
        if value is not None:
            self._record(TEMPLATE_KEY_PREFIX + name, value, header)

    def _lambda_alias(
        self, node: dict[str, Any], scope: tuple[str, ...], file: str
    ) -> None:
        name = node.get("name")
        header = self._header(node, file)
        if (
            not isinstance(name, str)
            or not name
            or not header
            or "(anonymous)" in scope
        ):
            return
        record = direct_lambda_record(node)
        if record is None:
            return
        primary = primary_lambda_call_operator(record)
        if primary is None:
            return
        template, method = primary
        first_parameter = next(
            (
                c
                for c in ast_inner(method)
                if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
            ),
            None,
        )
        if first_parameter is None or not first_parameter.get(
            "explicitObjectParameter"
        ):
            return
        children = ast_inner(template)
        parameters = [
            c
            for c in children
            if isinstance(c, dict) and c.get("kind") in _TEMPLATE_PARAM_KINDS
        ]
        if not parameters or any(
            param.get("kind") not in {"TemplateTypeParmDecl", "NonTypeTemplateParmDecl"}
            for param in parameters
        ):
            return
        packs = [
            i
            for i, param in enumerate(parameters)
            if _is_template_parameter_pack(param)
        ]
        if packs and packs != [len(parameters) - 1]:
            return
        key = LAMBDA_KEY_PREFIX + "::".join((*scope, name))
        value = self._associated_constraints(
            children, method, header=header, normalize_pack=bool(packs)
        )
        if value is not None:
            self._record(key, value, header)

    def _associated_constraints(
        self,
        children: list[Any],
        method: dict[str, Any] | None,
        *,
        header: str,
        normalize_pack: bool = False,
        function_fold: bool = False,
        names: tuple[str, ...] | None = None,
    ) -> str | None:
        def is_constraint(node: Any) -> bool:
            return _is_expression(node) or (
                normalize_pack
                and isinstance(node, dict)
                and node.get("kind") == "FoldExpandedConstraint"
            )

        constraints: list[tuple[dict[str, Any], bool]] = []
        for child in children:
            if not isinstance(child, dict):
                continue
            if child.get("kind") in _TEMPLATE_PARAM_KINDS:
                from_pack = normalize_pack and _is_template_parameter_pack(child)
                constraints.extend(
                    (c, from_pack)
                    for c in ast_inner(child)
                    if isinstance(c, dict)
                    and (
                        c.get("kind") == "ConceptSpecializationExpr"
                        or (
                            from_pack
                            and c.get("kind")
                            in {"CXXFoldExpr", "FoldExpandedConstraint"}
                        )
                    )
                )
            elif is_constraint(child):
                constraints.append((child, False))
        if method is not None:
            constraints.extend(
                (c, False) for c in ast_inner(method) if is_constraint(c)
            )
        names = _type_param_names(children) if names is None else names
        atoms: list[str] = []
        for expr, implicit in constraints:
            if normalize_pack:
                normalized = normalize_pack_folds(
                    expr,
                    header,
                    self._read_span,
                    self._index.concept_name,
                    implicit=implicit,
                )
                if normalized is None:
                    return None
                expr = normalized
            atoms.extend(
                self._atoms(
                    expr,
                    names,
                    header=header,
                    symbolic_refs=True,
                    function_fold=function_fold,
                )
            )
        return encode_conjunctive(atoms)

    # -- atoms ---------------------------------------------------------------

    def _with_dependent_references(
        self, atom: str, expr: dict[str, Any], names: tuple[str, ...], header: str
    ) -> str:
        refs = dependent_references(expr, names, header, self._read_span)
        if any(ref is not None for ref in refs):
            return encode_dependent_atom(atom, json.dumps(refs))
        return atom

    def _atoms(
        self,
        expr: dict[str, Any],
        names: tuple[str, ...],
        *,
        header: str,
        symbolic_refs: bool,
        function_fold: bool = False,
    ) -> Iterator[str]:
        kind = expr.get("kind")
        inner = [c for c in ast_inner(expr) if isinstance(c, dict)]
        if kind == "ParenExpr" and len(inner) == 1:
            yield from self._atoms(
                inner[0],
                names,
                header=header,
                symbolic_refs=symbolic_refs,
                function_fold=function_fold,
            )
            return
        if kind == "BinaryOperator" and expr.get("opcode") == "&&" and len(inner) == 2:
            for side in inner:
                yield from self._atoms(
                    side,
                    names,
                    header=header,
                    symbolic_refs=symbolic_refs,
                    function_fold=function_fold,
                )
            return
        if kind == "ConceptSpecializationExpr" and symbolic_refs:
            for child in inner:
                if child.get("kind") == "ImplicitConceptSpecializationDecl":
                    args = ",".join(
                        self._index.serialize(a, names) for a in ast_inner(child)
                    )
                    concept = self._index.concept_name(child)
                    yield f"{REF_ATOM_PREFIX}{concept}@{_digest(args)}"
                    return
        if kind == "RequiresExpr":
            positions = requirement_parameter_positions(inner)
            source_names = (
                *names,
                *(c.get("name", "") for c in inner if c.get("kind") == "ParmVarDecl"),
            )
            params = "|".join(
                self._index.serialize(c, names)
                for c in inner
                if c.get("kind") == "ParmVarDecl"
            )
            reqs = [c for c in inner if c.get("kind") != "ParmVarDecl"]
            if reqs:
                for req in reqs:
                    atom = encode_parameter_atom(
                        _digest("req", params, self._index.serialize(req, names)),
                        _digest(
                            "req",
                            params,
                            self._index.serialize(
                                req, names, local_parameters=positions
                            ),
                        ),
                    )
                    yield self._with_dependent_references(
                        atom, req, source_names, header
                    )
                return
        if kind == "CXXFoldExpr" and function_fold:
            normalized = normalize_pack_folds(
                expr, header, self._read_span, self._index.concept_name
            )
            if normalized is not None:
                yield encode_fold_atom(
                    _digest("atom", self._index.serialize(expr, names)),
                    _digest("atom", self._index.serialize(normalized, names)),
                )
                return
        atom = _digest("atom", self._index.serialize(expr, names))
        if (bound := _integer_bound(expr, inner)) is not None:
            operand, opcode, constant = bound
            refs = dependent_references(operand, names, header, self._read_span)
            if None not in refs:
                spelled = self._index.serialize(operand, names)
                atom = encode_bound_atom(
                    atom, _digest(spelled, json.dumps(refs)), opcode, constant
                )
        yield self._with_dependent_references(atom, expr, names, header)


def concept_constraint_entries(root: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Every concept and template constraint of a clang ``-ast-dump=json``
    root, as ``(key, encoded constraint, declaring header)``, before any
    public-set filtering. JSON-serializable, so a castxml run can carry the
    entries of its clang join and filter them by its own public set."""
    return list(_Collector(root).entries)


def public_concept_constraints(
    entries: list[tuple[str, str, str]],
    pub_header_segs: list[tuple[str, ...]],
    pub_dir_segs: list[tuple[str, ...]],
) -> dict[str, str]:
    """The table of the *entries* declared in a public header. A key two
    public declarations give different constraints is represented as a
    set of variants, without relying on their written order."""
    values: dict[str, set[str]] = defaultdict(set)
    assertions: dict[str, dict[str, str]] = defaultdict(dict)
    for key, value, header in entries:
        if key == ASSERTION_INVENTORY:
            values[key].add(value)
            continue
        origin = classify_origin(
            header, pub_header_segs, pub_dir_segs, have_public_set=True
        )
        if origin != ScopeOrigin.PUBLIC_HEADER:
            continue
        if key.startswith(ASSERTION_KEY_PREFIX):
            # perf-ok: Each assertion has its own serialized pair in the CastXML Clang join.
            predicate, spelling = json.loads(value)
            prior = assertions[key].get(predicate, spelling)
            assertions[key][predicate] = min(prior, spelling)
        else:
            values[key].add(value)
    table = {key: next(iter(rows)) for key, rows in values.items() if len(rows) == 1}
    table.update(
        (OVERLOAD_KEY_PREFIX + key, json.dumps(sorted(rows)))
        for key, rows in values.items()
        if len(rows) > 1 and key.startswith((TEMPLATE_KEY_PREFIX, MEMBER_KEY_PREFIX))
    )
    table.update(
        (key, json.dumps(predicates, sort_keys=True, ensure_ascii=False))
        for key, predicates in assertions.items()
    )
    return dict(sorted(table.items()))


def collect_cxx_concept_constraints(
    root: dict[str, Any] | None,
    pub_header_segs: list[tuple[str, ...]],
    pub_dir_segs: list[tuple[str, ...]],
    have_public_set: bool,
) -> dict[str, str] | None:
    """The public headers' concept and template-constraint table, or ``None``
    when it cannot be modelled (no AST, or no declared public set)."""
    if not isinstance(root, dict) or not have_public_set:
        return None
    return public_concept_constraints(
        concept_constraint_entries(root), pub_header_segs, pub_dir_segs
    )
