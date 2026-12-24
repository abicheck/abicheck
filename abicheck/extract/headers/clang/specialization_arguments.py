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

"""Concrete argument spelling for Clang class-template specializations."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from ....name_classification import strip_anonymous_type_location
from .ast_inner import ast_inner


def positional_specialization_name(node: dict[str, Any], spelling: str) -> str:
    """Bind dependent identifiers in a partial specialization by AST position."""
    if node.get("kind") != "ClassTemplatePartialSpecializationDecl":
        return spelling
    prefixes = {
        "TemplateTypeParmDecl": "type",
        "NonTypeTemplateParmDecl": "non-type",
        "TemplateTemplateParmDecl": "template",
    }
    bindings = {
        p["name"]: f"{prefixes[p['kind']]}-parameter-{p['depth']}-{p['index']}"
        for p in ast_inner(node)
        if isinstance(p, dict)
        and p.get("kind") in prefixes
        and p.get("name")
        and "depth" in p
        and "index" in p
    }
    head, sep, args = spelling.partition("<")
    if not bindings or not sep:
        return spelling
    tokens = re.compile(
        r""" "(?:\\.|[^"\\])*" | '(?:\\.|[^'\\])*' | [A-Za-z_]\w* """, re.X
    )

    def substitute(match: re.Match[str]) -> str:
        if args[: match.start()].rstrip().endswith(("::", ".")):
            return match[0]
        return bindings.get(match[0], match[0])

    return head + sep + tokens.sub(substitute, args)


#: Plain integer parameter types whose Clang JSON ``value`` matches the
#: argument in base references (e.g. ``A<3>``).
#: Enumeration values lose the enumerator spelling (e.g. ``Color::Red``).
#: Pointer, floating-point and structural arguments need separate evidence.
_SAFE_NONTYPE_INT_TYPES = frozenset(
    {
        "int",
        "unsigned int",
        "long",
        "unsigned long",
        "long long",
        "unsigned long long",
        "short",
        "unsigned short",
    }
)


def _specialization_spelling(
    node: dict[str, Any],
    name: str,
    param_kinds: Sequence[str | None] | None,
    param_defaults: Sequence[str | None] | None = None,
    param_names: Sequence[str | None] | None = None,
    *,
    resolved_arguments: Mapping[int, str] | None = None,
) -> str | None:
    """A ``ClassTemplateSpecializationDecl``'s own ``Name<Arg1, Arg2>``
    spelling, reconstructed from its direct ``TemplateArgument`` children --
    matching what clang's own type printer produces on a base-reference
    site's ``type.qualType``/``desugaredQualType`` (confirmed with real
    clang builds, see :func:`build_specialization_index`'s docstring for the
    exact repros this reproduces).

    ``None`` when any argument isn't reproducible with confidence: a type
    argument's own ``type.qualType`` is always trusted, but a non-type
    argument's raw ``value`` is trusted ONLY when *param_kinds* confirms
    (by position) that the corresponding template parameter is one of
    :data:`_SAFE_NONTYPE_INT_TYPES` or ``bool``. Clang stores ``true`` as
    ``-1`` or ``1`` depending on the target, and ``false`` as ``0``. A trailing pack of concrete type
    arguments preserves its element order, including an explicitly empty
    pack. Unresolved expressions and unsupported pack elements return
    ``None`` so the caller can leave the specialization unindexed.

    A specialization ALWAYS carries a ``TemplateArgument`` for every
    parameter, including one a base reference omitted because it equals
    its own default (``template <class T, class U = int> struct A; struct
    D : A<double> {...};`` reports arguments for BOTH ``T`` and ``U``) --
    confirmed with a real clang build that joining all of them
    unconditionally produces ``"A<double, int>"``, which never matches the
    referring site's own ``"A<double>"`` (Codex review, fresh evidence). So
    once *args* is fully built, trailing entries that exactly equal their
    own parameter's default spelling (*param_defaults*, by position) are
    popped -- confirmed this reproduces the referring site's spelling
    EXACTLY, for both an omitted default AND one written out explicitly
    with the identical value: ``struct D : A<double, int> {...};`` reports
    ``type.qualType == "A<double, int>"`` (as literally written) but
    ``type.desugaredQualType == "A<double>"`` (defaults collapsed) --
    ``_base_qualnames`` already prefers ``desugaredQualType`` whenever
    present, so both the omitted-default and the explicit-matching-value
    spellings resolve to the identical `"A<double>"` this collapses to.

    A default can also be DEPENDENT on an earlier parameter
    (``template <class T, class U = T> struct A;``) -- its
    *param_defaults* entry is the literal, unsubstituted text of the
    default (``"T"``), which never equals a real resolved argument
    (``"double"``) by plain string comparison (Codex review, fresh
    evidence: confirmed this left `struct D : A<double> {...};`
    unresolvable, the identical false-positive shape as the undropped-
    default gap above). When a default spelling exactly matches an
    EARLIER parameter's own bare name (*param_names*), it's substituted
    with that earlier parameter's own already-resolved argument before
    comparing -- always safe (a dependent default can only name an
    earlier parameter, never itself or a later one, so the substitution
    source is always already resolved in *args* by the time it's needed).
    Complex dependent defaults stay unsubstituted. The partial-pattern reader
    can supply an argument already resolved from a bound parameter reference.
    """
    arguments = [
        child
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "TemplateArgument"
    ]
    if not arguments:
        return None
    args = []
    pack = []
    for idx, child in enumerate(arguments):
        if resolved_arguments and idx in resolved_arguments:
            args.append(resolved_arguments[idx])
            continue
        if spelling := _type_argument(child):
            args.append(spelling)
            continue
        if child.get("isPack") and idx == len(arguments) - 1:
            for element in ast_inner(child):
                spelling = _type_argument(element)
                if not spelling:
                    return None
                pack.append(spelling)
            break
        if "value" in child:
            safe = param_kinds[idx] if param_kinds and idx < len(param_kinds) else None
            value = child["value"]
            if safe == "bool":
                if type(value) is not int or value not in (0, -1, 1):
                    return None
                args.append("true" if value else "false")
            elif safe not in _SAFE_NONTYPE_INT_TYPES:
                return None
            elif safe.startswith("unsigned") and type(value) is int and value < 0:
                # Clang's JSON sign-extends integral arguments, including unsigned ones.
                return None
            else:
                args.append(str(value))
            continue
        return None
    if param_defaults and not pack:
        name_positions = (
            {n: i for i, n in enumerate(param_names) if n} if param_names else {}
        )
        while args:
            pos = len(args) - 1
            if pos >= len(param_defaults):
                break
            default = param_defaults[pos]
            if default is not None and default in name_positions:
                dep_pos = name_positions[default]
                if dep_pos < len(args):
                    default = args[dep_pos]
            if default != args[-1]:
                break
            args.pop()
        if not args:
            # EVERY argument was popped as matching its own default --
            # clang still prints an explicit, empty angle-bracket pair
            # (`"A<>"`), never a bare `"A"` (Codex review, fresh evidence;
            # confirmed with a real clang build:
            # `template<class T=int> struct A {...}; struct D : A<> {...};`
            # gives `bases[0].type.qualType == "A<>"` on the base
            # reference). Returning `None` here (as the earlier
            # no-arguments-at-all case above correctly does, for a
            # template-template argument/pack-expansion/zero-parameter
            # shape) would degrade this to an unresolvable base even
            # though every argument is safely known -- unlike that case,
            # this one has real, fully-resolved argument data; it's only
            # the resulting spelling that happens to be the empty list.
            return f"{name}<>"
    return f"{name}<{', '.join((*args, *pack))}>"


def _type_argument(node: Any) -> str | None:
    if (
        not isinstance(node, dict)
        or node.get("kind") != "TemplateArgument"
        or node.get("isPack")
    ):
        return None
    type_obj = node.get("type")
    if not isinstance(type_obj, dict) or not type_obj.get("qualType"):
        return None
    return strip_anonymous_type_location(str(type_obj["qualType"]))
