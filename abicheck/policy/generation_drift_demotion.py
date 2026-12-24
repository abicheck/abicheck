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

"""Demote spelling-only drift between operands of different extractor
generations (ADR-062 D2 fallback; bug class
``storage.cross_generation_spelling_drift``).

``storage/generation_migrations.py`` rewrites every spelling change a
generation bump *declared*. A change nobody declared still diffs an older
baseline's spelling against a fresh one. When the two operands were extracted
by different generations, a type-spelling finding whose old and new values
differ only in an identifier the old snapshot never declares (and that is not
a C/C++ builtin) is far more likely an extractor respelling than a real type
change, so it is demoted to ``COMPATIBLE_WITH_RISK`` with the reason
"extractor-generation drift; re-dump baseline". It is annotated, never
removed (ADR-067 record before disposing): the finding, its old and new
values and the rule stay in the report.

Never applies when both operands share a generation, never to a finding a
prior rule already modulated, and never when the punctuation/qualifier
skeleton differs (``T*`` -> ``T&`` stays a break), when a builtin is renamed
(``int`` -> ``long``), or when the old identifier names a type the old
snapshot declares (``Foo`` -> ``Bar``).

A generation that declared it restores erased array bounds (its
``SPELLING_MIGRATIONS`` row's ``restores_erased_extents``) demotes a finding
whose older DWARF-sourced spelling is the newer one with every run of bounds
erased to ``[]`` (``char[]`` against ``char[8]``): the older DWARF extractor
wrote every array that way.

A generation that declared an array-extent shift (its ``SPELLING_MIGRATIONS``
row's ``extent_shift``, passed in by the workflow) also demotes a finding
whose spellings differ only by every differing ``[N]`` growing by exactly
that shift: castxml spelled an extent as its last index before generation 15.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..model.castxml_spelling_artifacts import (
    is_castxml_opaque_function_type,
    mentions_function_type_tag,
)
from ..model.cc_attributes import CC_ATTRIBUTE_BASES
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.declarations import Param
from ..model.name_heuristics import (
    NameHeuristicEffect,
    StructuralFact,
    register_name_heuristic,
)
from ..model.restrict_qualifier import strip_restrict
from ..model.semantic_ir_variable_payload import DWARF_PRODUCER
from ..model.signature_token_scan import _split_top_level_commas
from ..model.snapshot import AbiSnapshot

__all__ = [
    "GENERATION_DRIFT_REASON",
    "GENERATION_DRIFT_RULE",
    "demote_erased_extent_drift",
    "demote_old_callable_type_drift",
    "demote_generation_spelling_drift",
    "is_erased_extent_drift",
    "is_extent_shift_drift",
    "is_spelling_only_drift",
]

GENERATION_DRIFT_RULE = "extractor_generation_drift"
GENERATION_DRIFT_REASON = "extractor-generation drift; re-dump baseline"

#: Kinds whose old/new values are type spellings.
_SPELLING_KINDS = frozenset(
    {
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
        ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        ChangeKind.TYPEDEF_BASE_CHANGED,
        ChangeKind.PUBLIC_TYPEDEF_TARGET_CHANGED,
        ChangeKind.UNSPECIFIED_RETURN_NOW_NAMED,
        # The retype pass re-kinds ``T[N]`` -> ``T[M]`` as a parameter, which
        # keeps both spellings: the drift reason still applies.
        ChangeKind.ABI_EQUIVALENT_TYPE_CHANGED,
    }
)

#: Builtin and keyword spellings: renaming one is a real type change.
_BUILTINS = frozenset(
    {
        "void",
        "bool",
        "char",
        "wchar_t",
        "char8_t",
        "char16_t",
        "char32_t",
        "short",
        "int",
        "long",
        "signed",
        "unsigned",
        "float",
        "double",
        "const",
        "volatile",
        "restrict",
        "__restrict",
        "struct",
        "class",
        "union",
        "enum",
        "typename",
        "_Bool",
        "_Complex",
        "__int128",
        "size_t",
        "ptrdiff_t",
        "nullptr_t",
        "int8_t",
        "int16_t",
        "int32_t",
        "int64_t",
        "uint8_t",
        "uint16_t",
        "uint32_t",
        "uint64_t",
        "intptr_t",
        "uintptr_t",
    }
)

_IDENT = re.compile(r"[A-Za-z_]\w*")
_TOKEN = re.compile(r"[A-Za-z_]\w*|\S")
#: Like ``_TOKEN``, but keeps a multi-digit extent (``[10]``) one token.
_EXTENT_TOKEN = re.compile(r"[A-Za-z_]\w*|\d+|\S")


def _declared_names(snapshot: AbiSnapshot) -> frozenset[str]:
    declarations = snapshot.declarations
    names: set[str] = set()
    spelled = [t.name for t in declarations.types]
    spelled += [e.name for e in declarations.enums]
    spelled += list(declarations.typedefs)
    for name in spelled:
        names.update(_IDENT.findall(name))
    return frozenset(names)


def is_spelling_only_drift(old: str, new: str, old_declared: Iterable[str]) -> bool:
    """Whether *old* -> *new* differs only by renaming identifiers that are
    neither builtins nor names *old_declared* holds, keeping the skeleton."""
    declared = frozenset(old_declared)
    if _is_opaque_callback_respelled(old, new, declared):
        return True
    if _conflicting_calling_conventions(old, new):
        # ms_abi against sysv_abi is a real change of the argument registers,
        # not an identifier respelling: the generic rule below must not see it.
        return False
    if _is_subroutine_respelled(old, new) or _is_calling_convention_respelled(old, new):
        return True
    if _is_calling_convention_respelled(new, old):
        return True
    old_t, new_t = _TOKEN.findall(old), _TOKEN.findall(new)
    if len(old_t) != len(new_t) or old_t == new_t:
        return False
    for a, b in zip(old_t, new_t, strict=True):
        if a == b:
            continue
        if not (_IDENT.fullmatch(a) and _IDENT.fullmatch(b)):
            return False  # punctuation, qualifier or literal skeleton changed
        if a in _BUILTINS or b in _BUILTINS or a in declared:
            return False
    return True


def _is_opaque_callback_respelled(old: str, new: str, declared: frozenset[str]) -> bool:
    """Whether *old* is castxml's pre-generation-16 opaque ``FunctionType``
    tag and *new* a full function declarator (``int (*)(int)``).

    The stored tag dropped the callback's signature, so the pair cannot say
    whether the signature changed: drift, not evidence of a break. A real
    type the old snapshot declares as ``FunctionType`` is not the tag. The
    declarator around the callback (pointer, reference, cv, array) was stored
    and must match: a pointer that became a reference, or a changed pointer
    depth, is a real change. Array extents are not compared, since castxml
    respelled them across generations.
    """
    if (
        "FunctionType" in declared
        or mentions_function_type_tag(new)
        or not is_castxml_opaque_function_type(old, "castxml")
        # Reached only for a spelling the anchored predicate accepted, where
        # ``_Atomic`` can only be the castxml wrapper, never part of a name.
        or "_Atomic" in old
    ):
        return False
    declarator = _FUNCTION_DECLARATOR.match(new)
    if declarator is None:
        return False
    stored = _OPAQUE_CV_PREFIX.sub("", old).removeprefix("FunctionType")
    return _wrapper_shape(stored) == _wrapper_shape(declarator.group(1))


#: ``ret (DECLARATOR)(params)`` -- the declarator castxml's generation-16
#: renderer writes around a function type.
_FUNCTION_DECLARATOR = re.compile(r"^[^()]*\(([^()]*)\)\s*\(")
_OPAQUE_CV_PREFIX = re.compile(r"^(?:(?:const|volatile)\s+)*")
_WRAPPER_TOKEN = re.compile(r"[*&]|\[\d*\]|\bconst\b|\bvolatile\b")
_MEMBER_WRAPPERS = r"(?:[\s*&]|\[\d*\]|\bconst\b|\bvolatile\b)*"
_OPAQUE_MEMBER = re.compile(
    r"((?:const\s+|volatile\s+)*)(OffsetType|MethodType)"
    r"((?:[\s*&]|\[\d*\]|\bconst\b|\bvolatile\b)*)"
)
_MEMBER_OWNER = re.compile(r"(?:[\w:]+(?:<[^()]*>)?)::\*")
_CALLABLE_TYPE_GENERATION = 108


def _type_operand_depth_drift(
    change: Change, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    """A Clang depth changed while the qualifying type spelling stayed equal."""
    before = old.function_map.get(change.symbol)
    after = new.function_map.get(change.symbol)
    if before is None or after is None:
        return False
    if change.kind is ChangeKind.RETURN_POINTER_LEVEL_CHANGED:
        return (
            before.return_type == after.return_type
            and "(" in before.return_type
            and before.return_pointer_depth != after.return_pointer_depth
        )
    if len(before.params) != len(after.params):
        return False
    pairs = tuple(zip(before.params, after.params, strict=True))
    return all(
        a.type == b.type and (a.pointer_depth == b.pointer_depth or "(" in a.type)
        for a, b in pairs
    ) and any(
        (str(a.pointer_depth), str(b.pointer_depth))
        == (change.old_value, change.new_value)
        for a, b in pairs
    )


def _member_spelling_restored(
    pair: tuple[str, str], *, declared: frozenset[str]
) -> bool:
    """Match opaque CastXML slots only where the outer declarator agrees."""
    before, after = map(_split_top_level_commas, pair)
    if len(before) != len(after):
        return False
    restored = False
    for a, b in zip(before, after, strict=True):
        if a == b:
            continue
        opaque = _OPAQUE_MEMBER.fullmatch(a.strip())
        if opaque is None or opaque[2] in declared:
            return False
        if opaque[2] == "MethodType":
            function = _FUNCTION_DECLARATOR.match(b)
            if function is None or (owner := _MEMBER_OWNER.match(function[1])) is None:
                return False
            wrappers = "*" + function[1][owner.end() :]
        else:
            owner = _MEMBER_OWNER.search(b)
            if owner is None or _FUNCTION_DECLARATOR.match(b) is not None:
                return False
            wrappers, group_end, remainder = b[owner.end() :].partition(")")
            if re.fullmatch(_MEMBER_WRAPPERS, wrappers) is None or (
                group_end and re.fullmatch(r"(?:\[\d*\]\s*)+", remainder) is None
            ):
                return False
        # The old renderer wrote cv of a member pointer as a prefix.
        if _wrapper_shape(opaque[1] + opaque[3]) != _wrapper_shape(wrappers):
            return False
        restored = True
    return restored


def _old_castxml_member_types(operand: tuple[int, int, str | None]) -> bool:
    stale, current, producer = operand
    return stale < _CALLABLE_TYPE_GENERATION <= current and producer == "castxml"


_MEMBER_POINTER_SPELLING_DRIFT = register_name_heuristic(
    "castxml_member_pointer_spelling_drift",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    lowers_from=tuple(sorted(k.name for k in _SPELLING_KINDS)),
    description="an older CastXML snapshot reports an opaque member-pointer type",
    matcher=_member_spelling_restored,
    confirmed_by=StructuralFact(
        "policy.generation_drift_demotion.old_castxml_member_types",
        _old_castxml_member_types,
    ),
    patterns=(_MEMBER_OWNER, _OPAQUE_MEMBER),
)


def _confirmed_member_spelling_drift(
    pair: tuple[str, str],
    declared: frozenset[str],
    provenance: tuple[int, int, str | None],
) -> bool:
    return _MEMBER_POINTER_SPELLING_DRIFT.confirmed(pair, provenance, declared=declared)


def demote_old_callable_type_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> None:
    """Keep findings from opaque member types and ambiguous varargs at risk."""
    stale, current = sorted((old_generation, new_generation))
    if not stale < _CALLABLE_TYPE_GENERATION <= current:
        return
    legacy_is_old = old_generation < new_generation
    legacy = old if legacy_is_old else new
    if legacy.ast_producer not in {"castxml", "clang"}:
        return
    provenance = stale, current, legacy.ast_producer
    variadic_kind = (
        ChangeKind.FUNC_VARIADIC_REMOVED
        if legacy_is_old
        else ChangeKind.FUNC_VARIADIC_ADDED
    )
    ellipsis_symbols: set[str] | None = None
    declared: frozenset[str] | None = None
    for change in changes:
        if change.effective_verdict is not None:
            continue
        if legacy.ast_producer == "clang" and change.kind == variadic_kind:
            if ellipsis_symbols is None:
                ellipsis_symbols = {
                    fn.mangled
                    for fn in legacy.declarations.functions
                    if fn.is_variadic
                    and (
                        "..." in fn.return_type
                        or any("..." in p.type for p in fn.params)
                    )
                }
            if change.symbol not in ellipsis_symbols:
                continue
            cause = "the older Clang snapshot can infer varargs from a nested ellipsis"
        elif (
            legacy.ast_producer == old.ast_producer == new.ast_producer == "clang"
            and change.kind
            in {
                ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
                ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
            }
            and _type_operand_depth_drift(change, old, new)
        ):
            cause = (
                "the older Clang snapshot could misread parentheses in a type specifier"
            )
        elif (
            legacy.ast_producer == "castxml"
            and change.kind in _SPELLING_KINDS
            and isinstance(change.old_value, str)
            and isinstance(change.new_value, str)
        ):
            before, after = change.old_value, change.new_value
            if not legacy_is_old:
                before, after = after, before
            if declared is None:
                declared = _declared_names(legacy)
            if not _confirmed_member_spelling_drift(
                (before, after), declared, provenance
            ):
                continue
            cause = "the older CastXML snapshot used opaque pointer-to-member types"
        else:
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = f"{GENERATION_DRIFT_REASON} ({cause})"


#: The DWARF spelling of a subroutine type before generation 29.
_DWARF_SUBROUTINE_TAG = "fn(...)"
#: A trailing ``__attribute__((name))`` a function type spells for a
#: non-default calling convention.
_CC_SUFFIX = re.compile(r"\s__attribute__\(\((?P<body>[^()]*(?:\([^()]*\))?)\)\)$")


def _is_subroutine_respelled(old: str, new: str) -> bool:
    """Whether *old* is a stored DWARF ``fn(...)`` (generation 28 and older) and
    *new* a full declarator with the same wrappers (``fn(...)*`` vs
    ``void (*)(int)``). The stored tag dropped the signature, so the pair says
    nothing about whether the signature changed."""
    if _DWARF_SUBROUTINE_TAG not in old or _DWARF_SUBROUTINE_TAG in new:
        return False
    declarator = _FUNCTION_DECLARATOR.match(new)
    if declarator is None:
        return False
    stored = old.replace(_DWARF_SUBROUTINE_TAG, "", 1)
    return _wrapper_shape(stored) == _wrapper_shape(declarator.group(1))


def _calling_convention_suffix(spelling: str) -> str | None:
    match = _CC_SUFFIX.search(spelling)
    if match is None:
        return None
    return match.group("body").strip()


def _conflicting_calling_conventions(old: str, new: str) -> bool:
    """Both spell a convention and the two conventions differ."""
    old_cc = _calling_convention_suffix(old)
    new_cc = _calling_convention_suffix(new)
    return old_cc is not None and new_cc is not None and old_cc != new_cc


def _is_calling_convention_respelled(old: str, new: str) -> bool:
    """Whether *new* is *old* plus one trailing calling-convention attribute.

    A generation before 29 dropped ``ms_abi``/``sysv_abi`` from castxml's
    function types and from DWARF's subroutine types, so the older baseline
    lacks a convention the fresh read spells. Only the suffix may differ: the
    signature before it is compared as written."""
    match = _CC_SUFFIX.search(new)
    if match is None or _CC_SUFFIX.search(old):
        return False
    base = match.group("body").split("(", 1)[0].strip()
    return base in CC_ATTRIBUTE_BASES and new[: match.start()] == old


def _wrapper_shape(declarator: str) -> tuple[str, ...]:
    """Ordered pointer/reference/cv/array wrappers, array extents erased."""
    return tuple(
        "[]" if token.startswith("[") else token
        for token in _WRAPPER_TOKEN.findall(declarator)
    )


def is_extent_shift_drift(old: str, new: str, shift: int) -> bool:
    """Whether *old* -> *new* differs only in array extents (``[N]``), each
    differing one grown by exactly *shift*, keeping every other token."""
    if shift <= 0:
        return False
    old_t, new_t = _EXTENT_TOKEN.findall(old), _EXTENT_TOKEN.findall(new)
    if len(old_t) != len(new_t) or old_t == new_t:
        return False
    for index, (a, b) in enumerate(zip(old_t, new_t, strict=True)):
        if a == b:
            continue
        if not (a.isdigit() and b.isdigit()):
            return False
        if (
            index == 0
            or old_t[index - 1] != "["
            or old_t[index + 1 : index + 2] != ["]"]
        ):
            return False
        if int(b) - int(a) != shift:
            return False
    return True


def _spelling_pair_drifts(pair: tuple[str, str], *, declared: Iterable[str]) -> bool:
    return is_spelling_only_drift(pair[0], pair[1], declared)


def _generations_differ(generations: tuple[int, int]) -> bool:
    return generations[0] != generations[1]


_GENERATIONS_DIFFER = StructuralFact(
    "policy.generation_drift_demotion.generations_differ", _generations_differ
)


def _extent_pair_drifts(pair: tuple[str, str], *, shift: int) -> bool:
    return is_extent_shift_drift(pair[0], pair[1], shift)


#: The spelling check is a lowering-only name heuristic: the operands'
#: differing extractor generations are the structural fact that confirms it.
GENERATION_SPELLING_DRIFT = register_name_heuristic(
    "generation_spelling_drift",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    lowers_from=tuple(sorted(k.name for k in _SPELLING_KINDS)),
    description=(
        "a type spelling that differs only by renaming non-builtin, "
        "undeclared identifiers between operands of different extractor "
        "generations is extractor drift, not a type change"
    ),
    matcher=_spelling_pair_drifts,
    confirmed_by=_GENERATIONS_DIFFER,
    helpers=(
        is_spelling_only_drift,
        _declared_names,
        _is_opaque_callback_respelled,
        _is_subroutine_respelled,
        _is_calling_convention_respelled,
        _wrapper_shape,
    ),
    vocabularies=("_BUILTINS",),
    patterns=(
        _IDENT,
        _TOKEN,
        _FUNCTION_DECLARATOR,
        _OPAQUE_CV_PREFIX,
        _WRAPPER_TOKEN,
        _CC_SUFFIX,
    ),
)


#: The declared array-extent respelling, lowering-only the same way.
GENERATION_EXTENT_SHIFT_DRIFT = register_name_heuristic(
    "generation_extent_shift_drift",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    lowers_from=tuple(sorted(k.name for k in _SPELLING_KINDS)),
    description=(
        "a type spelling whose only difference is every differing array "
        "extent grown by the shift a SPELLING_MIGRATIONS row declared, "
        "between operands of different extractor generations, is extractor "
        "drift, not a type change"
    ),
    matcher=_extent_pair_drifts,
    confirmed_by=_GENERATIONS_DIFFER,
    helpers=(is_extent_shift_drift,),
    patterns=(_EXTENT_TOKEN,),
)


def demote_generation_spelling_drift(
    changes: list[Change],
    old: AbiSnapshot,
    old_generation: int,
    new_generation: int,
    *,
    extent_shift: int = 0,
) -> list[Change]:
    """Annotate each spelling-only finding between operands of different
    extractor generations as ``COMPATIBLE_WITH_RISK``. Mutates and returns
    *changes*; a no-op when the generations match. *extent_shift* is the
    array-extent respelling the generations in between declared."""
    if old_generation == new_generation:
        return changes
    declared: frozenset[str] | None = None
    for change in changes:
        if (
            change.effective_verdict is not None
            or change.kind not in _SPELLING_KINDS
            or not isinstance(change.old_value, str)
            or not isinstance(change.new_value, str)
        ):
            continue
        if declared is None:
            declared = _declared_names(old)
        pair = (change.old_value, change.new_value)
        generations = (old_generation, new_generation)
        if GENERATION_EXTENT_SHIFT_DRIFT.confirmed(
            pair, generations, shift=extent_shift
        ):
            cause = (
                f"a SPELLING_MIGRATIONS row declares array extents grown by "
                f"{extent_shift}, which no load-time rewrite can apply soundly"
            )
        elif GENERATION_SPELLING_DRIFT.confirmed(pair, generations, declared=declared):
            cause = "no SPELLING_MIGRATIONS rule covers this spelling"
        else:
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (old operand extractor generation "
            f"{old_generation or 'unstated'}, new {new_generation or 'unstated'}; "
            f"{cause})"
        )
    return changes


#: The extractor generation that stopped DWARF hiding a restrict-qualified
#: pointer's indirection: before it, ``int *restrict`` was recorded at depth 0,
#: from generation 32 at depth 1 (extract/dwarf_snapshot's pointer-depth walk).
RESTRICT_DEPTH_GENERATION = 32

_RESTRICT_DEPTH_KINDS = frozenset(
    {ChangeKind.FUNC_PARAMS_CHANGED, ChangeKind.PARAM_POINTER_LEVEL_CHANGED}
)


def _restrict_depth_position(stale: Param, live: Param) -> bool:
    """Whether a parameter pair differs only by the pre-32 restrict depth.

    *stale* is the operand whose generation predates
    :data:`RESTRICT_DEPTH_GENERATION`: it recorded a restrict pointer at depth
    0, where the live operand records depth 1 and the same spelling otherwise.
    Equal parameters are also accepted, so a function with one artifact
    position and otherwise equal parameters is judged on that position alone.
    """
    if stale.type == live.type and stale.pointer_depth == live.pointer_depth:
        return True
    return (
        stale.pointer_depth == 0
        and live.pointer_depth == 1
        and "restrict" in live.type
        and strip_restrict(stale.type) == strip_restrict(live.type)
    )


def demote_restrict_depth_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> list[Change]:
    """Annotate a restrict-depth artifact between operands of different
    extractor generations as ``COMPATIBLE_WITH_RISK``.

    A parameter-level finding is demoted only when the operand that predates
    :data:`RESTRICT_DEPTH_GENERATION` is the one that recorded the restrict
    pointer at depth 0, and every differing parameter of its function is that
    artifact, with the return type unchanged. Anything else stays as it was.
    """
    if old_generation == new_generation:
        return changes
    if old_generation < RESTRICT_DEPTH_GENERATION <= new_generation:
        stale, live, stale_is_old = old, new, True
    elif new_generation < RESTRICT_DEPTH_GENERATION <= old_generation:
        stale, live, stale_is_old = new, old, False
    else:
        return changes
    for change in changes:
        if (
            change.effective_verdict is not None
            or change.kind not in _RESTRICT_DEPTH_KINDS
        ):
            continue
        stale_fn = stale.function_map.get(change.symbol)
        live_fn = live.function_map.get(change.symbol)
        if (
            stale_fn is None
            or live_fn is None
            or len(stale_fn.params) != len(live_fn.params)
        ):
            continue
        if stale_fn.return_type != live_fn.return_type:
            continue
        pairs = list(zip(stale_fn.params, live_fn.params))
        if not all(_restrict_depth_position(a, b) for a, b in pairs):
            continue
        if all(
            a.pointer_depth == b.pointer_depth and a.type == b.type for a, b in pairs
        ):
            continue  # no artifact position: not this cause
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (old operand extractor generation "
            f"{old_generation or 'unstated'}, new {new_generation or 'unstated'}; "
            f"a restrict-qualified pointer parameter was recorded at depth "
            f"{0 if stale_is_old else 1} by the older extractor and at depth "
            f"{1 if stale_is_old else 0} now)"
        )
    return changes


#: One run of array bounds (``[8]``, ``[2][3]``, ``[]``) in a spelling.
_EXTENT_RUN = re.compile(r"(?:\[\s*\d*\s*\])+")


def is_erased_extent_drift(stale: str, live: str) -> bool:
    """Whether *stale* is *live* with every run of array bounds erased: the
    spelling the pre-45 DWARF extractor wrote for a bounded array
    (``char[8]`` -> ``char[]``, ``int[2][3]`` -> ``int[]``). An array DIE
    nested in another wrote one ``[]`` per DIE (``int[][]``), never more
    than the live spelling has dimensions. Any other difference, a changed
    bound included, is not."""
    if stale == live or "[]" not in stale:
        return False
    stale_runs, live_runs = _EXTENT_RUN.findall(stale), _EXTENT_RUN.findall(live)
    # A stale spelling that states any bound is not an erased one.
    if any(c.isdigit() for run in stale_runs for c in run):
        return False
    if len(stale_runs) != len(live_runs) or any(
        old.count("[") > new.count("[")
        for old, new in zip(stale_runs, live_runs, strict=True)
    ):
        return False
    return _EXTENT_RUN.sub("[]", live) == _EXTENT_RUN.sub("[]", stale)


def _erased_pair_drifts(pair: tuple[str, str], *, stale_is_old: bool) -> bool:
    old, new = pair
    return (
        is_erased_extent_drift(old, new)
        if stale_is_old
        else is_erased_extent_drift(new, old)
    )


#: The DWARF array-bound respelling, lowering-only like the rules above.
GENERATION_ERASED_EXTENT_DRIFT = register_name_heuristic(
    "generation_erased_extent_drift",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    lowers_from=tuple(sorted(k.name for k in _SPELLING_KINDS)),
    description=(
        "a type spelling whose older, DWARF-sourced side is the newer one with "
        "its array bounds erased to [] -- the spelling a SPELLING_MIGRATIONS "
        "row declares it stopped writing -- between operands of different "
        "extractor generations, is extractor drift, not a type change"
    ),
    matcher=_erased_pair_drifts,
    confirmed_by=_GENERATIONS_DIFFER,
    helpers=(is_erased_extent_drift,),
    patterns=(_EXTENT_RUN,),
)


def _types_from_dwarf(snap: AbiSnapshot) -> bool:
    """Whether *snap*'s types were read from DWARF, by positive evidence:
    every canonical entity names the ``dwarf`` producer. The debug block
    itself cannot say so (PDB, BTF and CTF write into it too, with
    ``has_dwarf=True``), and an unknown producer is not demoted."""
    ir = snap.semantic_ir
    if snap.from_headers or ir is None:
        return False
    producers = {entity.producer for entity in ir.occurrences.values()}
    return producers == {DWARF_PRODUCER}


def demote_erased_extent_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
    *,
    restored: bool,
) -> list[Change]:
    """Annotate a finding whose only difference is the array bounds the
    older operand's DWARF extractor erased as ``COMPATIBLE_WITH_RISK``.

    *restored* is whether a generation between the two declared it restores
    erased bounds. The stale operand is the older generation's, and only one
    whose types came from DWARF wrote ``T[]`` for a bounded array, so a
    ``T[]`` read from headers, PDB, BTF or CTF (a flexible array member), or
    from an unknown producer, against ``T[8]`` is never demoted.
    """
    if not restored or old_generation == new_generation:
        return changes
    stale_is_old = old_generation < new_generation
    if not _types_from_dwarf(old if stale_is_old else new):
        return changes
    generations = (old_generation, new_generation)
    for change in changes:
        if (
            change.effective_verdict is not None
            or change.kind not in _SPELLING_KINDS
            or not isinstance(change.old_value, str)
            or not isinstance(change.new_value, str)
        ):
            continue
        pair = (change.old_value, change.new_value)
        if not GENERATION_ERASED_EXTENT_DRIFT.confirmed(
            pair, generations, stale_is_old=stale_is_old
        ):
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (old operand extractor generation "
            f"{old_generation or 'unstated'}, new {new_generation or 'unstated'}; "
            f"the older DWARF extractor spelled every bounded array as 'T[]', "
            f"which no load-time rewrite can restore)"
        )
    return changes
