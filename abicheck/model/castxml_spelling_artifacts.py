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

"""Producer-specific type-spelling ARTIFACT recognition for
``extract.semantic_normalizer`` (ADR-063 Phase 6).

Split out of ``semantic_normalizer.py`` (its only caller) purely to keep
that file under the AI-readiness gate's 800-line production maximum for a
new file -- this module's own contents are otherwise that module's, not a
separate design decision, the identical reason ``model.declarator_
qualifiers.py`` was split out of ``model.signature_normalization.py`` one
round earlier (that module's own docstring). Every function here answers
one question: is this raw type-spelling text a genuine, comparable
canonical spelling, or one of a small, named set of producer-specific
artifacts (an unresolved-type sentinel, a structural fingerprint, an
opaque fallback tag) that must not be published as ``Fact.present(...)``?

Leaf module: imports only stdlib ``re``, per ADR-061 D10's leaf-module
contract for a module split out purely for size, not for a new dependency
direction.
"""

from __future__ import annotations

import re

__all__ = [
    "has_unresolved_component",
    "is_castxml_opaque_function_type",
    "mentions_function_type_tag",
    "CLANG_EXPR_FINGERPRINT_RE",
]

#: Both header-AST backends use this literal as their type-resolution
#: placeholder when a type couldn't be followed -- a typedef's underlying
#: type, a function's return/parameter type, or a variable's own type
#: (``dumper_castxml.py``/``dumper_castxml_typedefs.py``/``dumper_clang.py``,
#: verified directly) -- never a real, structurally-fixed type spelling. See
#: its use in :func:`has_unresolved_component` below.
_UNRESOLVED_TYPE_SENTINEL = "?"
_DWARF_MEMBER_POINTER_FALLBACK = re.compile(
    r"(?:const |volatile |restrict |_Atomic )*DW_TAG_ptr_to_member_type"
    r"(?:\s*[&*]|\[\d*\]| (?:const|volatile|restrict))*"
)

#: castxml's own literal wrapper prefix for an ``_Atomic`` type
#: (``extract/headers/castxml/type_resolution.py``'s ``AtomicType`` branch)
#: -- see :func:`has_unresolved_component`'s own docstring for why this
#: is treated as transparent rather than a real, depth-increasing paren.
_ATOMIC_WRAPPER_PREFIX = "_Atomic("

#: ``dumper_clang_expr._expr_fingerprint``'s own literal prefix
#: (``"expr:" + sha256(...)[:16]``) -- the value it stamps onto a
#: constant's compound initializer (anything beyond a lone literal) is a
#: build-stable STRUCTURAL fingerprint, not a spelling of the source text,
#: and that module's own docstring is explicit that "cross-backend constant
#: *values* are not expected to match" for exactly this case (castxml's
#: `init` always carries the raw source-text initializer, never a
#: fingerprint). Used in ``normalize_header_ast``'s constants loop
#: (Codex review, sixth round, fresh evidence) to recognize this one
#: producer-specific encoding structurally -- by the value's own shape, not
#: by branching on ``producer == "clang"`` -- and mark it
#: ``Fact.unsupported()`` rather than ``Fact.present(...)``, the same
#: "state genuinely incomparable evidence honestly" discipline ADR-063
#: Phase 0 established: publishing the fingerprint as a confirmed spelling
#: would make `merge_semantic_ir` report a spurious conflict against
#: castxml's real initializer text for every unchanged compound constant.
#:
#: Matches the FULL fingerprint shape -- ``"expr:"`` plus exactly 16
#: lowercase hex digits -- not merely the ``"expr:"`` prefix (Codex review,
#: tenth round, fresh evidence: a plain prefix test also matches castxml's
#: raw, verbatim source-text initializer whenever it happens to spell a
#: qualified name whose next component is literally ``expr``, e.g.
#: ``"expr::NAMESPACE_VALUE"`` for an expression-template library's
#: ``expr::`` namespace -- no fingerprint involved at all, and misreading it
#: as one would silently discard real castxml constant evidence). Mirrors
#: ``diff_default_value_reliability._is_expr_fingerprint``'s identical
#: shape check, duplicated rather than imported since that module is a
#: `compare`-layer detector-reliability leaf, not one `extract/` depends on
#: for anything else -- that module already fixed this identical
#: prefix-vs-full-shape mistake once (PR #720); this is the second,
#: independent site it applies to.
CLANG_EXPR_FINGERPRINT_RE = re.compile(r"^expr:[0-9a-f]{16}$")

#: castxml's own opaque-tag fallback (``extract/headers/castxml/
#: type_resolution.py``'s ``type_name_uncached``, final ``return
#: el.get("name", tag)`` line) for an anonymous ``FunctionType`` node --
#: castxml's resolver has no dedicated branch for one (unlike
#: ``Struct``/``Class``/``Union``/``Typedef``/... above it), so a direct
#: function-pointer parameter/variable/return type resolves to the literal
#: tag string ``"FunctionType"`` wrapped in whatever pointer/reference sigil
#: surrounds it (``"FunctionType*"``), never a real declarator spelling like
#: clang's own ``"void (*)(int)"``. The identical shape is already a named,
#: worked-around castxml limitation elsewhere in this codebase --
#: ``idioms._is_callback_type`` checks for this exact substring for the same
#: reason. Used by :func:`is_castxml_opaque_function_type` (Codex review,
#: ninth round, fresh evidence) to mark such a spelling ``Fact.
#: unsupported()`` rather than ``Fact.present(...)``: castxml did not fail
#: to resolve the type (this is not `_UNRESOLVED_TYPE_SENTINEL`'s "?" at
#: all -- the resolver ran and produced a real, if useless, answer), it
#: structurally cannot render a comparable spelling for it -- publishing the
#: opaque tag as canonical made `merge_semantic_ir` report a spurious
#: conflict against clang's real, useful spelling for an unchanged callback
#: parameter, the same class of "state genuinely incomparable evidence
#: honestly" fix as the clang expr-fingerprint constant case above.
#:
#: **Anchored to the WHOLE (cv/sigil-stripped) string, not a bare substring
#: test (Codex review, eleventh round, fresh evidence).** A naive
#: ``"FunctionType" in raw_type`` also matches a real, legitimately-named
#: type like ``"MyFunctionTypeWrapper*"`` -- castxml's ``Struct``/``Class``
#: branch resolves such a name correctly and verbatim, no opacity involved
#: at all, so substring containment anywhere in the string wrongly rejects
#: a perfectly good spelling. The opaque fallback's own contribution is
#: always exactly the bare tag text with nothing else glued directly onto
#: it -- every character around it comes from an OUTER wrapping node
#: (a pointer/reference sigil, a cv keyword), never concatenated onto the
#: tag itself -- so anchoring requires the entire string to be that exact
#: token, cv-prefixed and/or sigil-suffixed, and nothing else. This does
#: NOT (and structurally cannot, from text alone) distinguish the opaque
#: fallback from a real type that happens to be named EXACTLY
#: ``"FunctionType"`` with no extra characters (``struct FunctionType``)
#: -- the same accepted residual ``idioms._is_callback_type`` already
#: carries for its own, coarser substring check; resolving that fully
#: needs real structural evidence from the parser (which XML tag actually
#: produced the string), not a normalizer-only text fix.
#:
#: **A cv-qualifier can also appear AFTER a pointer/reference sigil, not
#: only before the tag (Codex review, thirteenth round, fresh evidence).**
#: ``type_resolution.py``'s own ``CvQualifiedType`` branch renders a
#: ``CvQualifiedType`` directly wrapping a ``PointerType``/``ReferenceType``
#: (i.e. a cv-qualified POINTER VALUE, not a cv-qualified pointee) as a
#: SUFFIX -- ``f"{base} {qual_str}"`` -- matching this codebase's own
#: "T * const" convention elsewhere (see that function's own docstring), so
#: a const function-pointer resolves to ``"FunctionType* const"``, not
#: ``"const FunctionType*"``. The regex allows a cv-keyword run after
#: EVERY sigil (not just the last), since castxml's recursive wrapping can
#: in principle nest more than one (``"FunctionType** const volatile"``).
#:
#: **A SIZED array suffix wraps the opaque tag too, not only the unsized
#: ``"[]"`` (Codex review, sixteenth round, fresh evidence).** castxml's
#: ``ArrayType`` renderer spells a fixed-size array of function pointers
#: (``void (*callbacks[3])(int)``) as ``"FunctionType*[3]"`` -- the digit
#: count is part of the array-wrapper syntax, not the opaque tag's own
#: text, the identical "outer wrapping node, not glued onto the tag"
#: reasoning the pointer/reference/cv branches above already rely on. An
#: earlier revision matched only ``"[]"`` (the unsized case, e.g. a
#: function-pointer array PARAMETER, which decays to a pointer with no
#: bound), so a sized array publishes the opaque tag as ``Fact.present``
#: instead of ``Fact.unsupported()``, conflicting in a hybrid dump against
#: clang's real, complete declarator for an unchanged callback array.
#:
#: **An ``_Atomic(...)`` wrapper can enclose the whole opaque spelling too
#: (Codex review, seventeenth round, fresh evidence).** castxml's
#: resolver composes `_Atomic(void (*)(int)) callback` into
#: ``"_Atomic(FunctionType*)"`` -- the identical "outer wrapping node,
#: not glued onto the tag" shape the pointer/cv/array branches above
#: already accept, just realized as a real paren pair instead of a sigil
#: or keyword (mirroring `has_unresolved_component`'s own pre-existing
#: `_ATOMIC_WRAPPER_PREFIX` transparent-wrapper treatment for the
#: identical `_Atomic(...)` composition on the unresolved-sentinel side).
#: An earlier revision of this regex had no `_Atomic(...)` branch at all,
#: so this shape fell through as a real, present spelling, conflicting in
#: a hybrid dump against clang's complete `_Atomic(void (*)(int))`
#: spelling while keeping the opaque, useless base value.
#:
#: **The `_Atomic(...)`-wrapped form can ITSELF be wrapped again, the
#: same way the bare tag can (Codex review, eighteenth round, fresh
#: evidence).** `const _Atomic(void (*)(int)) callback`,
#: `_Atomic(void (*)(int)) *callback`, and an array of atomic callbacks
#: render as `"const _Atomic(FunctionType*)"`, `"_Atomic(FunctionType*)*"`,
#: and `"_Atomic(FunctionType*)[N]"` respectively -- a cv-prefix/sigil/
#: array wrapper OUTSIDE the `_Atomic(...)` parens, on top of the wrapper
#: already recognized INSIDE them. The seventeenth round's fix treated
#: `_Atomic(...)` as only ever the WHOLE string, so none of these
#: further-wrapped shapes matched, and the normalizer published
#: castxml's opaque fallback as present -- a false conflict against
#: clang's complete declarator in a hybrid dump, instead of backfilling
#: it. Fixed by factoring the cv-prefix/sigil/array wrapping into its own
#: reusable pattern and applying it uniformly around BOTH atoms (the bare
#: tag, and the whole `_Atomic(...)` group) rather than duplicating it
#: for each: nesting a SECOND `_Atomic(...)` is not modeled (this
#: normalizer has no evidence castxml ever emits one), so the wrapping
#: pattern used inside the parens is the same one used outside them,
#: just not recursively.
_CASTXML_OPAQUE_FUNCTION_TYPE_CV_PREFIX = r"(?:(?:const|volatile)\s+)*"
_CASTXML_OPAQUE_FUNCTION_TYPE_WRAPPING = (
    r"(?:\s*(?:[*&]|\[\d*\])(?:\s+(?:const|volatile))*)*"
)
_CASTXML_OPAQUE_FUNCTION_TYPE_ATOM = (
    r"(?:_Atomic\(FunctionType"
    rf"{_CASTXML_OPAQUE_FUNCTION_TYPE_WRAPPING}\)|FunctionType)"
)
_CASTXML_OPAQUE_FUNCTION_TYPE_RE = re.compile(
    rf"^{_CASTXML_OPAQUE_FUNCTION_TYPE_CV_PREFIX}"
    rf"{_CASTXML_OPAQUE_FUNCTION_TYPE_ATOM}"
    rf"{_CASTXML_OPAQUE_FUNCTION_TYPE_WRAPPING}$"
)


def is_castxml_opaque_function_type(raw_type: str, producer: str) -> bool:
    """Whether *raw_type* is castxml's own opaque ``FunctionType`` fallback
    spelling -- see :data:`_CASTXML_OPAQUE_FUNCTION_TYPE_RE`'s own comment.

    Gated on *producer* (Codex review, eleventh round, fresh evidence: an
    earlier revision fired for clang too) -- clang never emits this literal
    tag text at all, so a clang-produced type spelling matching this shape
    can only be a real, legitimately-named type, never this artifact.
    """
    return producer == "castxml" and bool(
        _CASTXML_OPAQUE_FUNCTION_TYPE_RE.match(raw_type)
    )


#: The bare ``FunctionType`` identifier as a whole word: not glued to a longer
#: identifier on either side (``MyFunctionTypeWrapper``, ``FunctionTypeT``,
#: ``FunctionType_t``, ``1FunctionType``).
_FUNCTION_TYPE_TAG_TOKEN_RE = re.compile(r"(?<!\w)FunctionType(?!\w)")


def mentions_function_type_tag(spelling: str) -> bool:
    """Whether *spelling* contains the castxml opaque tag ``FunctionType`` as
    a whole token, anywhere in the string.

    Use this when the question is "does this spelling mention the tag at
    all" (for example, a declarator that embeds a callback parameter). Use
    :func:`is_castxml_opaque_function_type` when the question is "is this
    spelling exactly the opaque fallback". A bare ``"FunctionType" in s``
    test is wrong for both: it also matches real names such as
    ``MyFunctionTypeWrapper*``.
    """
    return _FUNCTION_TYPE_TAG_TOKEN_RE.search(spelling) is not None


def has_unresolved_component(raw_type: str) -> bool:
    """Whether *raw_type* embeds castxml's unresolved-type sentinel
    anywhere, not only as the WHOLE string (Codex review, second round,
    fresh evidence).

    castxml's own type resolver (``extract/headers/castxml/type_resolution.
    py``'s ``type_name_uncached``) composes an unresolved nested type into
    the ENCLOSING spelling rather than only ever returning the bare
    ``"?"`` itself — a pointer/reference/array wrapping an unresolvable
    pointee renders as ``"?*"``/``"?&"``/``"?[]"``, and a cv-qualified one
    as ``"const ?"`` -- so an exact-equality check (correct for the
    typedef branch's own ``underlying`` value, which is always the
    OUTERMOST ``type_name()`` call's result with nothing further wrapped
    around it) misses every one of these composite shapes for a function/
    parameter/variable type.

    **A plain substring test is NOT safe (Codex review, third round, fresh
    evidence): a real, fully-resolved type spelling CAN legally contain a
    literal ``"?"`` character** -- clang emits one verbatim for a
    dependent, unevaluated ternary expression inside a `decltype(...)` (a
    non-type template argument/parameter's own spelling, e.g.
    ``"S<decltype(flag ? A{} : B{})>"``). Distinguishing the two requires
    exactly the discriminator that makes this safe again: every
    ``"?"`` this resolver's own sentinel ever produces sits at NESTING
    DEPTH ZERO in the string -- the recursive wrapping above only ever
    prepends/appends a bare pointer/reference sigil, array brackets, or a
    cv keyword directly beside it, never inside a `(...)`/`<...>`
    grouping -- while a ternary's ``"?"`` is, by C++ grammar, only ever
    reachable inside an expression context, which for a *type* spelling
    means inside a `decltype(...)`'s parens or a template argument list's
    angle brackets (both already open by the time such a ``"?"`` is
    reached). So this function walks *raw_type* tracking depth over
    ``()``/``[]``/``<>``, and reports unresolved only for a ``"?"`` found
    at depth 0 -- never one already inside a bracketed grouping.

    **One wrapper is a deliberate, named exception (Codex review, fourth
    round, fresh evidence): castxml's own ``_Atomic(...)`` composition.**
    ``type_name_uncached``'s ``AtomicType`` branch renders an unresolved
    wrapped type as the literal ``"_Atomic(?)"`` -- genuine sentinel
    output, using a REAL parenthesis pair as part of the resolver's own
    grammar, not an expression context a real, resolved ``"?"`` could ever
    be found inside instead. Depth-tracking alone would treat that
    ``"("`` exactly like a `decltype(...)`'s, hiding the sentinel at depth
    1 and wrongly reporting the composite as resolved. ``"_Atomic("`` is
    therefore recognized as a transparent token -- skipped without
    incrementing depth -- so a sentinel directly inside it is still caught
    at its effective depth 0, the same treatment a bare `"?"` already gets.
    ``_Atomic(...)`` is also real, valid C11 syntax for an otherwise
    fully-resolved type (``"_Atomic(int)"``), which this special-casing
    does not disturb: only a literal ``"?"`` inside it is ever flagged.

    **Tracks a bracket-kind-aware STACK, not a flat depth counter (Codex
    review, seventh round, fresh evidence): a real right-shift operator
    inside a parenthesized non-type template argument is not two template
    closers.** For a resolved dependent type like ``"S<(N >> 1 ? 1 :
    2)>"``, a flat counter treats each ``>`` in the ``>>`` independently --
    decrementing depth twice for what is actually one shift-operator token
    sitting inside the `(...)` grouping, not two nested `<...>` closes --
    which drops the running depth to zero WHILE STILL INSIDE the
    parenthesized expression and misreads the ternary's own ``"?"`` as the
    sentinel, at real depth > 0. A ``">"`` legitimately closes a template
    level only when the innermost still-open bracket is itself a ``"<"``
    (``vector<vector<int>>``'s own ``>>`` closes two, since each one's
    innermost open bracket at the time it's processed IS a ``"<"``); when
    the innermost open bracket is a ``"("``/``"["`` instead, a ``">"`` is a
    real, resolved operator character belonging to that expression --
    comparison or shift -- and must not be popped as a bracket at all. A
    ``")"``/``"]"`` still pops unconditionally (matching this function's
    existing "never raise, degrade gracefully on malformed/adversarial
    input" discipline for every other close), and every genuinely
    ambiguous ``"<"``/``">"`` pair (a real less-than/greater-than
    comparison, not a template open/close) is an accepted, PRE-EXISTING
    residual this fix does not attempt to solve when it occurs OUTSIDE any
    ``(...)``/``[...]`` grouping -- doing so needs real expression parsing.
    **A ``"<"`` occurring INSIDE an already-open ``(...)``/``[...]`` IS
    handled, symmetrically with the ``">"`` rule above:** it only pushes a
    new bracket level when the innermost still-open entry is NOT itself a
    ``"("``/``"["`` -- i.e. only when genuinely at top level or already
    inside a real ``<...>``. A real comparison ``<`` sitting inside an
    already-open paren/bracket expression (``"S<(N < 0)>"``'s inner ``<``)
    is left untouched the same way its own closing ``>`` would be, so the
    two do not spuriously push a bracket level that a later, real ``)``
    would then incorrectly pop instead of the paren it actually closes.
    """
    if (
        "DW_TAG_ptr_to_member_type" in raw_type
        and _DWARF_MEMBER_POINTER_FALLBACK.fullmatch(raw_type)
    ):
        return True
    if _UNRESOLVED_TYPE_SENTINEL not in raw_type:
        # Only a sentinel character can make the walk below answer True.
        return False
    stack: list[str] = []
    i = 0
    n = len(raw_type)
    while i < n:
        if raw_type.startswith(_ATOMIC_WRAPPER_PREFIX, i):
            i += len(_ATOMIC_WRAPPER_PREFIX)
            continue
        ch = raw_type[i]
        if ch in "([":
            stack.append(ch)
        elif ch in ")]":
            if stack:
                stack.pop()
        elif ch == "<":
            if not stack or stack[-1] not in "([":
                stack.append(ch)
            # else: a real comparison operator character sitting inside a
            # paren/bracket expression context, not a template opener --
            # leave the stack untouched (symmetric with the ">" rule below).
        elif ch == ">":
            if stack and stack[-1] == "<":
                stack.pop()
            # else: a real comparison/shift-operator character sitting
            # inside a paren/bracket expression context, not a template
            # closer -- leave the stack untouched.
        elif ch == _UNRESOLVED_TYPE_SENTINEL and not stack:
            return True
        i += 1
    return False
