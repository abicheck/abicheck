# SPDX-License-Identifier: Apache-2.0
"""Read member-pointer parameters from compiler-rendered types."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Literal, NamedTuple

from .callback_noexcept import direct_function_indirection
from .fundamental_type import is_fundamental_type_spelling
from .signature_token_scan import _split_top_level_commas

_NameResolver = Callable[[str], str | None]

_QUALIFIED_NAME = r"(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*"
_BUILTIN = r"[A-Za-z_]\w*(?:\s+[A-Za-z_]\w*)*"
_CV = r"(?:(?:const|volatile)\b\s*)*"
_TRAILING_CV = r"(?:\s+(?:const|volatile)\b)*"
_NAMED_LEAF = re.compile(
    rf"(?P<leading_cv>{_CV})(?P<name>{_QUALIFIED_NAME})(?P<trailing_cv>{_TRAILING_CV})"
)
_ATOM = rf"(?:{_CV}{_QUALIFIED_NAME}{_TRAILING_CV}|{_BUILTIN})"
_BASE = rf"(?P<base>{_ATOM})"
_INDIRECT_LEAF = re.compile(
    rf"(?P<target>{_ATOM})\s*(?:(?P<reference>&&?)|\*\s*(?P<pointer_cv>{_CV}))"
)
_MEMBER_SLOT = (
    rf"(?P<owner>{_QUALIFIED_NAME})::\s*\*\s*(?P<value_cv>{_CV})"
    rf"(?:(?P<outer_ref>&&?)|(?P<outer_pointer>\*)\s*{_CV})?"
)
_FIELD_POINTER = r"\s*\*(?:\s*(?:const|volatile)\b)*"
_DATA_PARAMETER = re.compile(
    rf"(?P<base>{_ATOM}(?:{_FIELD_POINTER})*)(?:\s+|(?<=\*)){_MEMBER_SLOT}"
)
_FIXED_BOUND = r"\[\s*[1-9][0-9]*\s*\]"
_ARRAY_PARAMETER = re.compile(
    rf"{_BASE}\s*\(\s*{_MEMBER_SLOT}\s*\)"
    rf"(?P<bounds>\s*(?:\[\s*\]|{_FIXED_BOUND})(?:\s*{_FIXED_BOUND})*)"
)
_METHOD_DECLARATOR = (
    rf"\(\s*{_MEMBER_SLOT}\s*\)\s*"
    rf"\((?P<args>(?:[^()]|\([^()]*\))*)\)\s*(?P<method_cv>{_CV})(?P<method_ref>&&?)?"
    r"(?:\s*(?P<spec>noexcept)(?:\(\s*(?P<literal>true|false|0|1)\s*\))?)?"
)
_CALLABLE_RESULT = rf"(?P<base>{_ATOM}(?:\s*(?:&&?|\*\s*{_CV}))?)"
_METHOD_REFERENCE = re.compile(rf"{_CALLABLE_RESULT}\s*{_METHOD_DECLARATOR}")
_CALLBACK_FIELD_PARAMETER = re.compile(
    rf"{_CALLABLE_RESULT}\s*\(\s*\*\s*(?P<field_cv>{_CV}){_MEMBER_SLOT}\s*\)"
    r"\s*\((?P<args>[^()]*)\)"
    r"(?:\s*(?P<spec>noexcept)(?:\(\s*(?P<literal>true|false|0|1)\s*\))?)?"
)
_CALLBACK_RESULT_REFERENCE = re.compile(
    rf"{_BASE}\s*\(\s*(?:(?P<callback_ref>&&?)|\*\s*(?P<callback_cv>{_CV}))"
    rf"\s*{_METHOD_DECLARATOR}\s*\)"
    r"\s*\((?P<callback_args>[^()]*)\)"
    r"(?:\s*(?P<callback_spec>noexcept)(?:\(\s*(?P<callback_literal>true|false|0|1)\s*\))?)?"
)


class DirectMemberPointerParameter(NamedTuple):
    owner: str
    outer_indirection: str
    spelling: str
    named_types: tuple[str, ...] = ()

    @property
    def is_reference(self) -> bool:
        return self.outer_indirection in {"&", "&&"}


def _builtin(spelling: str) -> str | None:
    if re.fullmatch(_BUILTIN, spelling) and is_fundamental_type_spelling(spelling):
        return " ".join(spelling.split())
    return None


def _cv(spelling: str) -> str:
    words = spelling.split()
    return " ".join(word for word in ("const", "volatile") if word in words)


def _without_global_qualifier(name: str) -> str:
    return name.removeprefix("::")


def _atom(
    spelling: str, resolve_name: _NameResolver, *, drop_cv: bool
) -> tuple[str, str | None] | None:
    builtin = _builtin(spelling)
    if builtin is not None:
        if drop_cv:
            builtin = " ".join(
                word for word in builtin.split() if word not in ("const", "volatile")
            )
        return builtin, None
    nominal = _NAMED_LEAF.fullmatch(spelling)
    if nominal is None:
        return None
    name = resolve_name(nominal["name"])
    if name is None:
        return None
    qualifiers = (
        "" if drop_cv else _cv(f"{nominal['leading_cv']} {nominal['trailing_cv']}")
    )
    return (f"{qualifiers} {name}" if qualifiers else name), name


def _leaf(
    spelling: str, resolve_name: _NameResolver, *, by_value_argument: bool = False
) -> tuple[str, str | None] | None:
    spelling = spelling.strip()
    indirect = _INDIRECT_LEAF.fullmatch(spelling)
    if indirect is None:
        return _atom(spelling, resolve_name, drop_cv=by_value_argument)
    target = _atom(indirect["target"], resolve_name, drop_cv=False)
    if target is None:
        return None
    base, name = target
    reference = indirect["reference"]
    if reference is not None:
        return f"{base} {reference}", name
    # Function parameters erase pointer cv, while pointee cv survives.
    qualifiers = "" if by_value_argument else _cv(indirect["pointer_cv"])
    return f"{base} *{qualifiers}", name


def _data_member_type(
    spelling: str, resolve_name: _NameResolver
) -> tuple[str, str | None] | None:
    target, *pointers = spelling.split("*")
    leaf = _atom(target.strip(), resolve_name, drop_cv=False)
    if leaf is None or not pointers:
        return leaf
    base, name = leaf
    declarator = "".join(
        f"*{cv} " if (cv := _cv(layer)) else "*" for layer in pointers
    ).rstrip()
    return f"{base} {declarator}", name


def _arguments(
    spelling: str, resolve_name: _NameResolver, *, allow_callback: bool = False
) -> tuple[str, tuple[str, ...]] | None:
    if spelling.strip() in {"", "void"}:
        return "", ()
    parameters = [part.strip() for part in _split_top_level_commas(spelling)]
    rendered = []
    named_types = []
    for index, param in enumerate(parameters):
        if param == "..." and index == len(parameters) - 1:
            rendered.append(param)
            continue
        leaf = _leaf(param, resolve_name, by_value_argument=True)
        if leaf is not None:
            written, name = leaf
            rendered.append(written)
            if name is not None:
                named_types.append(name)
        else:
            if (
                not allow_callback
                or (callback := _callback_argument(param, resolve_name)) is None
            ):
                return None
            written, names = callback
            rendered.append(written)
            named_types.extend(names)
    return ", ".join(rendered), tuple(named_types)


def _callback_argument(
    spelling: str, resolve_name: _NameResolver
) -> tuple[str, tuple[str, ...]] | None:
    callback = direct_function_indirection(spelling)
    if callback is None:
        return None
    leaf = _leaf(callback.result, resolve_name)
    parameters = _arguments(callback.arguments, resolve_name)
    if leaf is None or parameters is None:
        return None
    base, name = leaf
    rendered, named_parameters = parameters
    names = (name, *named_parameters) if name is not None else named_parameters
    separator = "" if base.endswith(("*", "&")) else " "
    spec = " noexcept" if callback.nonthrowing else ""
    return f"{base}{separator}({callback.indirection})({rendered}){spec}", names


class MemberPointerValueCV(NamedTuple):
    prototype: str
    qualifiers: frozenset[str]
    indirection: str
    data_member: Literal["scalar", "array", "pointer"] | None
    pointer_field_value_type: str | None


def member_pointer_value_cv(spelling: str) -> MemberPointerValueCV | None:
    """Separate pointer-value cv and capture the value type for pointer fields."""
    match = (
        _METHOD_REFERENCE.fullmatch(spelling)
        or _CALLBACK_RESULT_REFERENCE.fullmatch(spelling)
        or _CALLBACK_FIELD_PARAMETER.fullmatch(spelling)
    )
    data_member: Literal["scalar", "array", "pointer"] | None = None
    if match is None:
        match = _ARRAY_PARAMETER.fullmatch(spelling)
        data_member = "array"
        if match is None:
            match = _DATA_PARAMETER.fullmatch(spelling)
            if match is not None:
                data_member = "pointer" if "*" in match["base"] else "scalar"
        if match is None or match["outer_pointer"] is not None:
            return None
    indirection = match["outer_pointer"] or match["outer_ref"] or ""
    if not indirection and data_member is None:
        return None
    start, end = match.span("value_cv")
    return MemberPointerValueCV(
        spelling[:start] + spelling[end:],
        frozenset(match["value_cv"].split()) if indirection else frozenset(),
        indirection,
        data_member,
        spelling[:start] if data_member == "pointer" else None,
    )


def direct_member_pointer_parameter(
    spelling: str,
    *,
    resolve_name: _NameResolver = _without_global_qualifier,
    resolve_owner: _NameResolver = _without_global_qualifier,
) -> DirectMemberPointerParameter | None:
    """Read a supported member pointer with at most one outer indirection.

    The caller can supply declaration lookup for the owner and named leaves. An unknown
    outer array bound and positive fixed bounds stay in declarator order.
    A data member can also have ordinary pointer levels around a simple leaf,
    or be a pointer to a function with simple arguments and result.
    Simple method results and arguments may include one indirection each.
    A method argument or result may be a pointer or reference to a function
    with simple leaves.
    """
    if "::*" not in spelling:
        return None
    method = _METHOD_REFERENCE.fullmatch(spelling)
    callback_result = (
        _CALLBACK_RESULT_REFERENCE.fullmatch(spelling) if method is None else None
    )
    method = method or callback_result
    array = _ARRAY_PARAMETER.fullmatch(spelling) if method is None else None
    callback_field = (
        _CALLBACK_FIELD_PARAMETER.fullmatch(spelling)
        if method is None and array is None
        else None
    )
    match = method or array or callback_field or _DATA_PARAMETER.fullmatch(spelling)
    if match is None:
        return None
    owner = resolve_owner(match["owner"])
    if owner is None:
        return None
    leaf = (
        _data_member_type(match["base"], resolve_name)
        if method is None and array is None and callback_field is None
        else _leaf(match["base"], resolve_name)
    )
    if leaf is None:
        return None
    base, name = leaf
    named_types: tuple[str, ...] = (name,) if name is not None else ()
    outer = match["outer_ref"] or match["outer_pointer"] or ""
    value_cv = _cv(match["value_cv"]) if outer else ""
    pointer = f"{owner}::*" + (f"{value_cv} " if value_cv else "") + outer
    separator = "" if base.endswith(("*", "&")) else " "
    if array is not None:
        bounds = "".join(array["bounds"].split())
        return DirectMemberPointerParameter(
            owner, outer, f"{base} ({pointer}){bounds}", named_types
        )
    if callback_field is not None:
        arguments = _arguments(callback_field["args"], resolve_name)
        if arguments is None:
            return None
        args, named_arguments = arguments
        field_cv = _cv(callback_field["field_cv"])
        field = f"*{field_cv} " if field_cv else "*"
        spec = (
            " noexcept"
            if callback_field["spec"]
            and callback_field["literal"] not in ("false", "0")
            else ""
        )
        return DirectMemberPointerParameter(
            owner,
            outer,
            f"{base}{separator}({field}{pointer})({args}){spec}",
            named_types + named_arguments,
        )
    if method is None:
        return DirectMemberPointerParameter(
            owner, outer, f"{base}{separator}{pointer}", named_types
        )
    parsed_arguments = _arguments(method["args"], resolve_name, allow_callback=True)
    if parsed_arguments is None:
        return None
    args, named_arguments = parsed_arguments
    suffix = " " + _cv(method["method_cv"]) if method["method_cv"].strip() else ""
    if method["method_ref"]:
        suffix += f" {method['method_ref']}"
    if method["spec"] and method["literal"] not in ("false", "0"):
        suffix += " noexcept"
    prototype = f"({pointer})({args}){suffix}"
    named_types += named_arguments
    if callback_result is not None:
        callback_arguments = _arguments(callback_result["callback_args"], resolve_name)
        if callback_arguments is None:
            return None
        written, callback_names = callback_arguments
        cv = _cv(callback_result["callback_cv"] or "")
        indirection = callback_result["callback_ref"] or (f"*{cv} " if cv else "*")
        spec = (
            " noexcept"
            if callback_result["callback_spec"]
            and callback_result["callback_literal"] not in ("false", "0")
            else ""
        )
        return DirectMemberPointerParameter(
            owner,
            outer,
            f"{base} ({indirection}{prototype})({written}){spec}",
            named_types + callback_names,
        )
    return DirectMemberPointerParameter(
        owner,
        outer,
        f"{base}{separator}{prototype}",
        named_types,
    )
