# SPDX-License-Identifier: Apache-2.0
"""Resolve direct scalar parameters in nested partial-specialization arguments."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from ....model.qualified_name_split import skip_template_arguments
from ...semantic_normalizer_template_args import split_template_arguments
from .ast_inner import ast_inner
from .macro_specialization_arguments import macro_nested_argument
from .scalar_member_aliases import ScalarMemberAliases, resolve_member_scalar_alias
from .specialization_arguments import _SAFE_NONTYPE_INT_TYPES

_QUALIFIED_NAME = re.compile(r"(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*\Z", re.ASCII)
_BINDINGS = dict[str, tuple[str, int, int]]
_BITINT = re.compile(r"((?:unsigned )?_BitInt)\(([A-Za-z_]\w*)\)\Z", re.ASCII)
_DEPENDENT_MEMBER = re.compile(
    r"typename\s+((?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)"
    r"(?:\s*<\s*([A-Za-z_]\w*)\s*>)?\s*::\s*([A-Za-z_]\w*)\Z",
    re.ASCII,
)
_SCALAR_TEST = re.compile(
    r"([A-Za-z0-9_-]+)\s*(==|!=)\s*(true|false|-?(?:0|[1-9][0-9]*))\Z", re.ASCII
)
_ENABLE_IF_TYPE = re.compile(
    r"(?:typename\s+)?((?:::)?(?:std::)?enable_if<.*>)::type\Z", re.DOTALL
)
_DECLVAL = r"(?:::)?std::declval\s*<\s*(?P<{}>[A-Za-z_]\w*)\s*>\s*\(\s*\)"
_DECLTYPE = re.compile(r"decltype\s*\((.*)\)\Z", re.DOTALL)
_DECLVAL_COMPARISON = re.compile(
    rf"{_DECLVAL.format('left')}\s*(==|!=)\s*{_DECLVAL.format('right')}", re.ASCII
)
_DECLVAL_MEMBER_CALL = re.compile(
    rf"{_DECLVAL.format('owner')}\s*\.\s*([A-Za-z_]\w*)\s*\(\s*\)", re.ASCII
)
_DECLVAL_SUBSCRIPT = re.compile(
    rf"{_DECLVAL.format('owner')}\s*\.\s*operator\s*\[\s*\]\s*\(\s*(0|[1-9][0-9]*)\s*\)",
    re.ASCII,
)
_ADDRESS_OF_CALL_OPERATOR = re.compile(
    r"&\s*([A-Za-z_]\w*)\s*::\s*operator\s*\(\s*\)", re.ASCII
)


def recover_partial_alias_arguments(
    arguments: list[dict[str, Any]],
    written: Callable[[], tuple[str, ...] | None],
    parameters: dict[str, tuple[int, int]],
    scalar_slots: dict[str, str],
) -> dict[int, str]:
    """Recover substitution predicates from supported dependent alias arguments."""
    if not parameters and not scalar_slots:
        return {}
    candidates = {
        index: spelling
        for index, argument in enumerate(arguments)
        if isinstance(spelling := (argument.get("type") or {}).get("qualType"), str)
        and (spelling == "void" or _ENABLE_IF_TYPE.fullmatch(spelling))
    }
    if not candidates:
        return {}
    spelled = written()
    if spelled is None or len(spelled) != len(arguments):
        return {}
    recovered = {}
    for index, canonical in candidates.items():
        spelling = re.sub(r"^typename\s+", "", spelled[index], count=1)
        source = _template_id(spelling)
        if canonical == "void":
            if (
                source is not None
                and source[0].removeprefix("::") == "std::void_t"
                and (predicate := _void_t_argument(source[1], parameters))
            ):
                recovered[index] = predicate
        elif _written_std_enable_if(spelling, source) and (
            predicate := _enable_if_argument(canonical, parameters, scalar_slots)
        ):
            recovered[index] = predicate
    return recovered


def _void_t_argument(
    operands: tuple[str, ...],
    parameters: dict[str, tuple[int, int]],
) -> str | None:
    predicates = []
    for operand in operands:
        if expression := _void_t_decltype(operand, parameters):
            predicates.append(expression)
            continue
        member = _DEPENDENT_MEMBER.fullmatch(operand)
        if member is None:
            return None
        owner, template_parameter, field = member.groups()
        slot = parameters.get(template_parameter or owner)
        if slot is None:
            return None
        depth, position = slot
        parameter = f"type-parameter-{depth}-{position}"
        qualifier = (
            f"{owner.removeprefix('::')}<{parameter}>"
            if template_parameter
            else parameter
        )
        predicates.append(f"typename {qualifier}::{field}")
    return f"std::void_t<{', '.join(predicates)}>" if predicates else None


def _void_t_decltype(
    operand: str, parameters: dict[str, tuple[int, int]]
) -> str | None:
    """Keep simple type-dependent tests whose expression Clang erases entirely."""
    if (decltype := _DECLTYPE.fullmatch(operand)) is None:
        return None
    expression = decltype[1].strip()
    slots = {
        name: f"type-parameter-{depth}-{index}"
        for name, (depth, index) in parameters.items()
    }
    if comparison := _DECLVAL_COMPARISON.fullmatch(expression):
        left, operator, right = comparison.groups()
        if left in slots and right in slots:
            return f"decltype(std::declval<{slots[left]}>() {operator} std::declval<{slots[right]}>())"
    if (call := _DECLVAL_MEMBER_CALL.fullmatch(expression)) and call[1] in slots:
        return f"decltype(std::declval<{slots[call[1]]}>().{call[2]}())"
    if (subscript := _DECLVAL_SUBSCRIPT.fullmatch(expression)) and subscript[
        1
    ] in slots:
        return f"decltype(std::declval<{slots[subscript[1]]}>().operator[]({subscript[2]}))"
    if (address := _ADDRESS_OF_CALL_OPERATOR.fullmatch(expression)) and address[
        1
    ] in slots:
        return f"decltype(&{slots[address[1]]}::operator())"
    return None


def _enable_if_argument(
    argument: str, parameters: dict[str, tuple[int, int]], scalar_slots: dict[str, str]
) -> str | None:
    match = _ENABLE_IF_TYPE.fullmatch(argument)
    if match is None or (canonical := _template_id(match[1])) is None:
        return None
    if len(canonical[1]) != 2 or canonical[1][1] != "void":
        return None
    predicate = _bound_enable_if_predicate(canonical[1][0], parameters, scalar_slots)
    return f"std::enable_if_t<{predicate}>" if predicate else None


def _written_std_enable_if(
    spelling: str, source: tuple[str, tuple[str, ...]] | None
) -> bool:
    if source is not None:
        return source[0].removeprefix("::") == "std::enable_if_t"
    match = _ENABLE_IF_TYPE.fullmatch(spelling)
    return bool(
        match
        and (direct := _template_id(match[1]))
        and direct[0].removeprefix("::") == "std::enable_if"
    )


def _bound_enable_if_operand(
    text: str, slots: dict[str, str], depth: int = 0
) -> str | None:
    """Keep qualified leaves and nested template-ids while binding local names."""
    if depth >= 16:
        return None
    if text in slots:
        return slots[text]
    parameter, _, member = text.partition("::")
    if parameter in slots and _QUALIFIED_NAME.fullmatch(member):
        return f"{slots[parameter]}::{member}"
    if _QUALIFIED_NAME.fullmatch(text) or re.fullmatch(r"-?(?:0|[1-9][0-9]*)", text):
        return text
    suffix = "::value" if text.endswith(">::value") else ""
    if (parsed := _template_id(text.removesuffix(suffix))) is None:
        return None
    name, arguments = parsed
    resolved = [_bound_enable_if_operand(arg, slots, depth + 1) for arg in arguments]
    if any(arg is None for arg in resolved):
        return None
    return f"{name}<{', '.join(arg for arg in resolved if arg is not None)}>{suffix}"


def _bound_enable_if_predicate(
    condition: str, parameters: dict[str, tuple[int, int]], scalar_slots: dict[str, str]
) -> str | None:
    slots = {
        name: f"type-parameter-{depth}-{index}"
        for name, (depth, index) in parameters.items()
    }
    # Clang can render a value parameter using its name or its ordinal.
    value_slots = {
        slot.replace("non-type-parameter-", "value-parameter-", 1): slot
        for slot in scalar_slots.values()
    }
    scalar_slots = {
        **scalar_slots,
        **value_slots,
        **{slot: slot for slot in scalar_slots.values()},
    }
    slots.update(scalar_slots)
    slots.update({slot: slot for slot in tuple(slots.values())})
    if condition.startswith("(") and condition.endswith(")"):
        condition = condition[1:-1].strip()
    terms = []
    for term in condition.split("&&"):
        term = term.strip()
        if test := _SCALAR_TEST.fullmatch(term):
            left, operator, right = test.groups()
            if left not in scalar_slots:
                return None
            terms.append(f"{scalar_slots[left]} {operator} {right}")
            continue
        negated = term.startswith("!")
        operand = _bound_enable_if_operand(
            term[1:].lstrip() if negated else term, slots
        )
        if operand is None:
            return None
        terms.append(f"!{operand}" if negated else operand)
    return " && ".join(terms)


def bitint_aliases(root: dict[str, Any]) -> dict[str, set[str]]:
    """Index direct width-forwarding type aliases by Clang's canonical type ID."""
    aliases: dict[str, set[str]] = {}
    pending = [root]
    while pending:
        node = pending.pop()
        kind = node.get("kind")
        if kind in ("TranslationUnitDecl", "NamespaceDecl", "LinkageSpecDecl"):
            pending.extend(c for c in ast_inner(node) if isinstance(c, dict))
        elif kind == "TypeAliasTemplateDecl":
            children = ast_inner(node)
            if len(children) != 2:
                continue
            width, alias = children
            if (
                width.get("kind") != "NonTypeTemplateParmDecl"
                or width.get("isParameterPack")
                or (width.get("type") or {}).get("qualType") != "int"
                or alias.get("kind") != "TypeAliasDecl"
            ):
                continue
            types = ast_inner(alias)
            if len(types) != 1 or types[0].get("kind") != "DependentBitIntType":
                continue
            type_node = types[0]
            match = _BITINT.fullmatch((type_node.get("type") or {}).get("qualType", ""))
            key, name = type_node.get("id"), alias.get("name")
            if (
                match
                and match[2] == width.get("name")
                and isinstance(key, str)
                and isinstance(name, str)
            ):
                aliases.setdefault(key, set()).add(name)
    return aliases


def resolve_bitint_argument(
    node: dict[str, Any],
    written: str,
    bindings: _BINDINGS,
    names: dict[str, str],
    aliases: Callable[[str], set[str]],
) -> tuple[str, str] | None:
    """Check the written width against the local slot and the canonical AST type."""
    match = _BITINT.fullmatch((node.get("type") or {}).get("qualType", ""))
    if match is None:
        return None
    direct = _BITINT.fullmatch(" ".join(written.split()))
    if direct:
        if direct.groups() != match.groups():
            return None
        width = direct[2]
    else:
        parsed = _template_id(written)
        node_id = node.get("id")
        if (
            parsed is None
            or len(parsed[1]) != 1
            or not isinstance(node_id, str)
            or parsed[0].rsplit("::", 1)[-1] not in aliases(node_id)
        ):
            return None
        (width,) = parsed[1]
    if (key := names.get(width)) is None:
        return None
    kind, depth, position = bindings[key]
    if kind != "int":
        return None
    return f"{match[1]}(non-type-parameter-{depth}-{position})", key


def written_partial_arguments(
    node: dict[str, Any],
    name: str,
    file: str,
    span: Callable[[str, int, int], str | None],
) -> tuple[str, ...] | None:
    """Read the template-id at the declaration name, using Clang byte offsets."""
    loc = node.get("loc") or {}
    extent = node.get("range") or {}
    begin, end = extent.get("begin") or {}, extent.get("end") or {}
    if any(
        k in point
        for point in (begin, loc, end)
        for k in ("expansionLoc", "spellingLoc")
    ):
        return None
    if any(point.get("file", file) != file for point in (begin, loc, end)):
        return None
    origin, start, stop, length = (
        begin.get("offset"),
        loc.get("offset"),
        end.get("offset"),
        end.get("tokLen"),
    )
    if (
        type(origin) is not int
        or type(start) is not int
        or type(stop) is not int
        or type(length) is not int
        or not 0 <= origin <= start < stop
    ):
        return None
    if origin != start:
        prefix = span(file, origin, start)
        if prefix is None or "#" in prefix:
            return None
    written = span(file, start, min(stop + length, start + 4096))
    if not written or not written.startswith(name):
        return None
    args = written[len(name) :].lstrip()
    close = skip_template_arguments(args, 0)
    if not close or args[close - 1] != ">" or "#" in args[:close]:
        return None
    return split_template_arguments(name + args[:close])


def _template_id(text: str) -> tuple[str, tuple[str, ...]] | None:
    prefix, sep, _ = text.partition("<")
    name = prefix.strip()
    if (
        not sep
        or not _QUALIFIED_NAME.fullmatch(name)
        or skip_template_arguments(text, len(prefix)) != len(text)
    ):
        return None
    if not text.endswith(">"):
        return None
    arguments = split_template_arguments(text)
    return (name, arguments) if arguments is not None else None


def _nested_template(argument: dict[str, Any]) -> dict[str, Any] | None:
    nodes = ast_inner(argument)
    while len(nodes) == 1 and isinstance(nodes[0], dict):
        node = nodes[0]
        if node.get("kind") == "TemplateSpecializationType":
            return node
        if node.get("kind") != "ElaboratedType":
            break
        nodes = ast_inner(node)
    return None


def qualify_nested_type_arguments(arguments: list[dict[str, Any]]) -> dict[int, str]:
    """Keep canonical class-template scopes that Clang omits from qualType."""
    return {
        index: spelling
        for index, argument in enumerate(arguments)
        if (spelling := _qualified_nested_type(argument)) is not None
    }


def _qualified_nested_type(argument: dict[str, Any], depth: int = 0) -> str | None:
    if depth >= 16 or (node := _nested_template(argument)) is None:
        return None
    spelling = (argument.get("type") or {}).get("qualType")
    if not isinstance(spelling, str) or (parsed := _template_id(spelling)) is None:
        return None
    original_name, original_parts = parsed
    name, parts = parsed
    template_name = node.get("templateName")
    if (
        isinstance(template_name, str)
        and _QUALIFIED_NAME.fullmatch(template_name)
        and "::" in template_name
        and template_name.rsplit("::", 1)[-1] == name.rsplit("::", 1)[-1]
    ):
        name = template_name.removeprefix("::")
    child_arguments = [
        item
        for child in ast_inner(node)
        if child.get("kind") == "TemplateArgument"
        for item in (ast_inner(child) if child.get("isPack") else (child,))
    ]
    if len(child_arguments) == len(parts):
        parts = tuple(
            _qualified_nested_type(child, depth + 1) or part
            for child, part in zip(child_arguments, parts, strict=True)
        )
    if name == original_name and parts == original_parts:
        return None
    return f"{name}<{', '.join(parts)}>"


def structural_parameter_type(node: dict[str, Any]) -> str | None:
    """Recognize dependent class template-id types in value parameter declarations."""
    info = node.get("type") or {}
    if info.get("typeAliasDeclId"):
        return None
    spelling = info.get("desugaredQualType") or info.get("qualType")
    if not isinstance(spelling, str) or (parsed := _template_id(spelling)) is None:
        return None
    name, arguments = parsed
    if not arguments or any(
        not re.fullmatch(r"[A-Za-z_]\w*", arg, re.ASCII) for arg in arguments
    ):
        return None
    return f"{name.rsplit('::', 1)[-1]}<{len(arguments)}>"


def _scalar_reference(
    argument: dict[str, Any],
    written: str,
    bindings: _BINDINGS,
    names: dict[str, str],
    *,
    in_type_expansion: bool = False,
) -> tuple[str, str] | None:
    nodes = ast_inner(argument)
    if len(nodes) != 1:
        return None
    ref = nodes[0]
    pack = ref.get("kind") == "PackExpansionExpr"
    if pack:
        parts = ast_inner(ref)
        if not written.endswith("...") or len(parts) != 1:
            return None
        ref = parts[0]
        written = written.removesuffix("...").rstrip()
        if ref.get("kind") == "SubstNonTypeTemplateParmExpr":
            parts = ast_inner(ref)
            if len(parts) != 2 or parts[0].get("kind") != "NonTypeTemplateParmDecl":
                return None
            ref = parts[1]
    cast_type = None
    if ref.get("kind") == "ImplicitCastExpr" and ref.get("castKind") == "IntegralCast":
        info = ref.get("type") or {}
        cast_type = info.get("desugaredQualType") or info.get("qualType")
        operands = ast_inner(ref)
        if cast_type not in _SAFE_NONTYPE_INT_TYPES or len(operands) != 1:
            return None
        ref = operands[0]
    if ref.get("kind") != "DeclRefExpr":
        return None
    decl = ref.get("referencedDecl") or {}
    local = names.get(written)
    if local is None or decl.get("kind") != "NonTypeTemplateParmDecl":
        return None
    info = ref.get("type") or {}
    expected, depth, position = bindings[local]
    bound_pack = expected.endswith("...")
    if (pack and not bound_pack) or (bound_pack and not (pack or in_type_expansion)):
        return None
    expected = expected.removesuffix("...")
    if "<" in expected:
        # For a direct class-valued reference Clang already validated the type
        # substitution. Clang 19 may print the inner primary's formal names.
        if structural_parameter_type(ref) != expected:
            return None
        prefix = "class-"
    else:
        if (info.get("desugaredQualType") or info.get("qualType")) != expected:
            return None
        prefix = "auto-" if expected == "auto" else ""
    # Clang can reuse the primary template's canonical parameter node. Use the
    # actual identifier at this argument position and check its scalar type.
    # A local AST reference, when present, must agree with the written binding.
    if (key := decl.get("id")) in bindings and key != local:
        return None
    slot = f"{prefix}non-type-parameter-{depth}-{position}"
    if cast_type is not None:
        if expected not in _SAFE_NONTYPE_INT_TYPES:
            return None
        slot = f"static_cast<{cast_type}>({slot})"
    return slot + ("..." if pack else ""), local


def uses_bound_scalar(written: str, names: dict[str, str]) -> bool:
    return bool(names.keys() & set(re.findall(r"\b[A-Za-z_]\w*\b", written)))


def _type_pack_pattern(argument: dict[str, Any]) -> dict[str, Any] | None:
    nodes = ast_inner(argument)
    if len(nodes) != 1 or not isinstance(expansion := nodes[0], dict):
        return None
    if expansion.get("kind") != "PackExpansionType":
        return None
    children = ast_inner(expansion)
    if len(children) != 1 or not isinstance(pattern := children[0], dict):
        return None
    return {"type": pattern.get("type"), "inner": [pattern]}


def resolve_nested_argument(
    argument: dict[str, Any],
    written: str,
    bindings: _BINDINGS,
    names: dict[str, str],
    *,
    depth: int = 0,
    in_type_expansion: bool = False,
) -> tuple[str, set[str]] | None:
    """Rebuild a template-id using its AST shape and source-level argument order."""
    if depth >= 16:
        return None
    if written.endswith("...") and (pattern := _type_pack_pattern(argument)):
        expanded = resolve_nested_argument(
            pattern,
            written[:-3].rstrip(),
            bindings,
            names,
            depth=depth + 1,
            in_type_expansion=True,
        )
        if expanded and any(bindings[key][0].endswith("...") for key in expanded[1]):
            return expanded[0] + "...", expanded[1]
        return None
    node = _nested_template(argument)
    written_id = _template_id(written)
    canonical_id = _template_id((argument.get("type") or {}).get("qualType") or "")
    if node is None or written_id is None or canonical_id is None:
        return None
    spelled_name, spelled = written_id
    canonical_name, canonical = canonical_id
    spelled_leaf = spelled_name.rsplit("::", 1)[-1]
    canonical_leaf = canonical_name.rsplit("::", 1)[-1]
    template_name = node.get("templateName")
    if (
        spelled_leaf == "index_sequence"
        and template_name == "std::integer_sequence"
        and len(canonical) == len(spelled) + 1
    ):
        # std::index_sequence supplies the element type of std::integer_sequence.
        spelled = (canonical[0], *spelled)
    elif spelled_leaf != canonical_leaf:
        return None
    # Clang can print a short name in qualType even when the AST has the
    # qualified template name (Clang 19 versus 22 for the same declaration).
    if (
        isinstance(template_name, str)
        and _QUALIFIED_NAME.fullmatch(template_name)
        and "::" in template_name
        and template_name.rsplit("::", 1)[-1] == canonical_name.rsplit("::", 1)[-1]
    ):
        canonical_name = template_name.removeprefix("::")
    children = [
        item
        for child in ast_inner(node)
        for item in (ast_inner(child) if child.get("isPack") else (child,))
    ]
    if len(children) != len(canonical) or len(spelled) > len(canonical):
        return None
    # The written type may omit trailing defaults already filled by Clang.
    # Only use builtin types, whose canonical AST does not depend on a binder.
    if not all(
        _is_concrete_builtin_argument(child) for child in children[len(spelled) :]
    ):
        return None
    spelled = (*spelled, *canonical[len(spelled) :])
    arguments = []
    used = set()
    for child, spelling, original in zip(children, spelled, canonical, strict=True):
        if (
            not isinstance(child, dict)
            or child.get("kind") != "TemplateArgument"
            or child.get("isPack")
        ):
            return None
        nodes = ast_inner(child)
        if child.get("isExpr") or (
            len(nodes) == 1 and nodes[0].get("kind") == "DeclRefExpr"
        ):
            if (
                resolved := _scalar_reference(
                    child,
                    spelling,
                    bindings,
                    names,
                    in_type_expansion=in_type_expansion,
                )
            ) is None:
                return None
            argument_text, declaration = resolved
            used.add(declaration)
        elif nested := resolve_nested_argument(
            child,
            spelling,
            bindings,
            names,
            depth=depth + 1,
            in_type_expansion=in_type_expansion,
        ):
            argument_text, nested_used = nested
            used.update(nested_used)
        elif child.get("type") and not uses_bound_scalar(spelling, names):
            argument_text = original
        else:
            return None
        arguments.append(argument_text)
    return f"{canonical_name}<{', '.join(arguments)}>", used


def resolve_partial_parameters(
    arguments: list[dict[str, Any]],
    param_kinds: Sequence[str | None] | None,
    bindings: dict[str, tuple[str, int, int]],
    array_bound_parameter: Callable[[str], tuple[str, int, int] | None],
    binding_names: dict[str, str],
    written_arguments: Callable[[], tuple[str, ...] | None],
    bitint_alias_names: Callable[[str], set[str]],
    enum_parameter: Callable[[int], str | None],
    enum_type: Callable[[dict[str, Any]], str | None],
    recovered_predicates: dict[int, str],
    type_parameter_names: dict[str, tuple[int, int]],
    member_aliases: Callable[[], ScalarMemberAliases],
    macro_expansion: bool = False,
) -> dict[int, str] | None:
    """Match scalar references by AST declaration ID, then spell by parameter order."""
    if not bindings:
        return {}
    if param_kinds is None:
        return None
    resolved = {}
    used = set()
    written: tuple[str, ...] | None = None
    read_written = False
    for index, argument in enumerate(arguments):
        # The record collector flattens additional type arguments of a pack.
        kind = param_kinds[index] if index < len(param_kinds) else None
        if index in recovered_predicates:
            # The predicate is not a deduced argument. Confirm the scalar
            # binder through the remaining structural arguments.
            continue
        inner = ast_inner(argument)
        if len(inner) != 1 or not isinstance(inner[0], dict):
            continue
        pack = argument.get("isPack") is True
        array = _dependent_array_argument(argument, inner[0])
        if pack:
            expansion = ast_inner(inner[0])
            if len(expansion) != 1 or expansion[0].get("kind") != "PackExpansionExpr":
                return None
            operands = ast_inner(expansion[0])
            if len(operands) != 1:
                return None
            element, ref = None, operands[0]
        elif array is not None:
            element, ref = array
        elif argument.get("isExpr"):
            element, ref = None, inner[0]
        else:
            spelling = (argument.get("type") or {}).get("qualType") or ""
            bitint = inner[0].get("kind") == "DependentBitIntType"
            if kind is not None or (not bitint and "<" not in spelling):
                continue
            if not read_written:
                written = written_arguments()
                read_written = True
            if (
                written is not None
                and index < len(written) <= len(arguments)
                and all(
                    _is_concrete_builtin_argument(tail)
                    for tail in arguments[len(written) :]
                )
            ):
                if bitint:
                    width = resolve_bitint_argument(
                        inner[0],
                        written[index],
                        bindings,
                        binding_names,
                        bitint_alias_names,
                    )
                    if width is None:
                        return None
                    resolved[index], width_declaration = width
                    used.add(width_declaration)
                    continue
                nested = resolve_nested_argument(
                    argument, written[index], bindings, binding_names
                )
                if nested is None and (member := _template_id(written[index])):
                    nested = resolve_member_scalar_alias(
                        argument,
                        member,
                        binding_names,
                        bindings,
                        type_parameter_names,
                        member_aliases,
                    )
                if nested is not None and nested[1]:
                    resolved[index] = nested[0]
                    used.update(nested[1])
                elif uses_bound_scalar(written[index], binding_names):
                    return None
            elif bitint:
                return None
            elif (
                macro_expansion
                and (
                    nested := macro_nested_argument(
                        argument,
                        bindings,
                        array_bound_parameter,
                        set(type_parameter_names.values()),
                    )
                )
                is not None
                and nested[1]
            ):
                resolved[index] = nested[0]
                used.update(nested[1])
            continue
        if ref.get("kind") != "DeclRefExpr":
            continue
        declaration = (ref.get("referencedDecl") or {}).get("id")
        if not isinstance(declaration, str):
            continue
        binding = bindings.get(declaration)
        if binding is None and element is not None:
            # Canonical array types can retain a bound from an earlier pattern.
            # Its scalar type and depth/index must still identify a local slot.
            canonical = array_bound_parameter(declaration)
            candidates = [key for key, value in bindings.items() if value == canonical]
            if len(candidates) == 1:
                declaration = candidates[0]
                binding = canonical
        if binding is None:
            continue
        spelling, depth, position = binding
        if pack:
            if not spelling.endswith("..."):
                return None
            spelling = spelling.removesuffix("...")
        if "<" in spelling:
            return None
        if element is None and kind != spelling:
            # The primary and the exact forwarded reference must name the
            # same enum. Clang may print the binder type without its scope.
            expected = enum_parameter(index)
            if expected is None or enum_type(ref.get("type") or {}) != expected:
                return None
        prefix = "auto-" if spelling == "auto" else ""
        slot = f"{prefix}non-type-parameter-{depth}-{position}"
        if pack:
            slot += "..."
        resolved[index] = slot if element is None else f"{element}[{slot}]"
        used.add(declaration)
    return resolved if used == bindings.keys() else None


def _is_concrete_builtin_argument(node: dict[str, Any]) -> bool:
    types = ast_inner(node)
    return len(types) == 1 and types[0].get("kind") == "BuiltinType"


def _dependent_array_argument(
    argument: dict[str, Any], node: dict[str, Any]
) -> tuple[str, dict[str, Any]] | None:
    """Recognize a simple array whose bound is a direct parameter reference."""
    if node.get("kind") == "QualType":
        qualified = ast_inner(node)
        if len(qualified) != 1 or not isinstance(qualified[0], dict):
            return None
        node = qualified[0]
    if node.get("kind") != "DependentSizedArrayType":
        return None
    children = ast_inner(node)
    if len(children) != 2 or any(not isinstance(c, dict) for c in children):
        return None
    element_type, ref = children
    if element_type.get("kind") not in ("BuiltinType", "TemplateTypeParmType"):
        return None
    bound = (ref.get("referencedDecl") or {}).get("name")
    spelled = (argument.get("type") or {}).get("qualType")
    suffix = f"[{bound}]"
    if not bound or not isinstance(spelled, str) or not spelled.endswith(suffix):
        return None
    return spelled.removesuffix(suffix), ref
