# Copyright 2026 Nikolay Petrov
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

"""Type-graph resolution for the castxml backend (ADR-061 D9).

Walks castxml's id-referenced type graph (``PointerType``, ``CvQualifiedType``,
``Typedef``, ``ElaboratedType``, ``ArrayType``, ...) to render a type
spelling, a pointer-nesting depth, an alignment, or a cv/restrict
qualification. Every function takes a
:class:`~.context.CastxmlParserContext` explicitly and reads/writes its
memoization caches directly, rather than being a bound method on the
monolithic parser class — the same "entity/responsibility modules share one
context object" shape D9 describes for parsed-entity modules, applied here
to the type-resolution responsibility every entity kind's parsing depends
on.
"""

from __future__ import annotations

from typing import Any
from xml.etree.ElementTree import Element

from ....model import ParamKind
from ....model.int_spelling import canonical_int_runs
from ....model.type_indirection import pointer_to_function_or_fixed_array
from ....name_classification import (
    strip_anonymous_type_location as _strip_anonymous_type_location,
)
from ...castxml_header_compat import FLOAT128_SPELLING, FLOAT128_STANDIN
from .calling_convention import native_calling_convention
from .context import CastxmlParserContext
from .native_type_spelling import native_type_spelling
from .specialization_names import clang_record_spelling, complete_specialization_leaf
from .vector_spellings import UNEXPRESSIBLE_TYPE_CLASSES


def type_name(ctx: CastxmlParserContext, id_: str, depth: int = 0) -> str:
    # Memoized by id alone (not depth): the same type id is commonly
    # resolved from thousands of call sites on a large ABI surface. A
    # depth-capped ("?") result is never cached, so reaching the same id
    # again within budget still resolves it properly.
    cached = ctx.type_name_cache.get(id_)
    if cached is not None:
        return cached
    result = type_name_uncached(ctx, id_, depth)
    if depth <= 10:
        ctx.type_name_cache[id_] = result
    return result


def type_name_uncached(ctx: CastxmlParserContext, id_: str, depth: int = 0) -> str:
    if depth > 10:
        return "?"
    el = ctx.resolve(id_)
    if el is None:
        return "?"
    tag = el.tag
    if tag in _DECLARATOR_TAGS or tag in {"FunctionType", "MethodType"}:
        spelled = _function_declarator_spelling(ctx, el, depth)
        if spelled is not None:
            return spelled
    if tag == "FundamentalType":
        return el.get("name", "?")
    if tag == "Enumeration":
        # Strip the same marker parse_enums() strips from the declaration.
        return _strip_anonymous_type_location(el.get("name", "?"))
    if tag == "PointerType":
        return type_name(ctx, el.get("type", ""), depth + 1) + "*"
    if tag == "ReferenceType":
        return type_name(ctx, el.get("type", ""), depth + 1) + "&"
    if tag == "RValueReferenceType":
        return type_name(ctx, el.get("type", ""), depth + 1) + "&&"
    if tag == "CvQualifiedType":
        return _cv_type_spelling(ctx, el, depth)
    if tag == "ElaboratedType":
        # castxml wraps an elaborated-type-specifier (`struct Foo`, `union
        # Foo`, `enum Foo` used directly rather than via a typedef) in an
        # ElaboratedType node with no `name` attribute of its own — resolve
        # through to the real underlying type instead of falling through to
        # the `tag` fallback below (which would literally return
        # "ElaboratedType").
        return type_name(ctx, el.get("type", ""), depth + 1)
    if tag in ("Struct", "Class", "Union"):
        if el.get("name") == FLOAT128_STANDIN:
            return FLOAT128_SPELLING  # extract/castxml_header_compat.py
        if el.get("name") is None:
            return _nameless_record_spelling(ctx, el, tag)
        # See strip_anonymous_type_location's docstring.
        return _strip_anonymous_type_location(el.get("name", "?"))
    if tag == "Typedef":
        return el.get("name", "?")
    if tag == "ArrayType":
        return _array_spelling(ctx, el, depth)
    if tag in {"VectorType", "ComplexType", "BitIntType", "PackIndexingType"}:
        return native_type_spelling(ctx, el, lambda tid: type_name(ctx, tid, depth + 1))
    if tag == "Unimplemented" and el.get("type_class") in UNEXPRESSIBLE_TYPE_CLASSES:
        # castxml drops a vector's element and lane count, and a complex or
        # bit-precise integer's spelling; the clang join (``vector_spellings``)
        # supplies it, or the node stays unresolved.
        return ctx.vector_spellings.get(id_, "Unimplemented")
    if tag == "AtomicType" or (
        tag == "Unimplemented" and el.get("type_class") == "Atomic"
    ):
        # CastXML emits either AtomicType or legacy Unimplemented/Atomic.
        # Preserve a wrapped type when present; retain a bare fallback.
        inner_id = el.get("type", "")
        return (
            f"_Atomic({type_name(ctx, inner_id, depth + 1)})" if inner_id else "_Atomic"
        )
    if tag == "AutoType":
        # An undeduced ``auto``/``decltype(auto)`` placeholder (a function
        # declared ``auto f();`` and defined elsewhere): castxml gives it no
        # name, and the tag fallback below would spell it "AutoType".
        return "auto"
    return el.get("name", tag)


#: The compiler builtin every target's ``<stdarg.h>`` ``va_list`` aliases.
_BUILTIN_VA_LIST = "__builtin_va_list"


def param_is_va_list(ctx: CastxmlParserContext, arg: Any) -> bool:
    """Whether castxml ``Argument`` *arg* was written as a ``va_list``.

    On a target whose ``va_list`` is an array (x86-64 System V) the
    parameter's ``type`` is the decayed ``__va_list_tag *``, and castxml
    keeps the written type in ``original_type``; elsewhere ``type`` itself is
    the alias. Either way the written type is a typedef chain (``va_list`` ->
    ``__gnuc_va_list`` -> ``__builtin_va_list``) that ends in the builtin,
    so following it is target-independent -- unlike the clang backend's
    ``__va_list_tag *`` spelling check. A qualifier on the alias (``const
    va_list``) is not followed, as in the clang backend.
    """
    node = ctx.resolve(arg.get("original_type") or arg.get("type", ""))
    for _ in range(11):
        if node is None:
            return False
        if node.tag == "Typedef":
            if node.get("name") == _BUILTIN_VA_LIST:
                return True
        elif node.tag != "ElaboratedType":
            return False
        node = ctx.resolve(node.get("type", ""))
    return False


def _array_bound(el: Any) -> str:
    """One ``[N]`` suffix for castxml ArrayType *el*.

    castxml's ``max`` is the last valid index, so the element count is
    ``max + 1``: ``float a[8]`` has ``max="7"`` and spells ``float[8]``.
    """
    max_ = el.get("max", "")
    if not max_:
        return "[]"
    try:
        count = int(max_) + 1
    except ValueError:
        return f"[{max_}]"
    return f"[{max(count, 0)}]"


def _array_spelling(ctx: CastxmlParserContext, el: Any, depth: int) -> str:
    """Spell a (possibly multi-dimensional) castxml ArrayType in C order.

    castxml nests ``int m[2][3]`` as ArrayType(2 elements) of ArrayType(3
    ints) -- an array of 2 arrays of 3 ``int``, which C writes outermost
    bound first. Collect the bounds of the directly nested ArrayType chain
    outermost-first, then spell the element type once, so the result is
    ``int[2][3]`` as the clang backend and DWARF spell it. Appending each
    outer bound after the already-spelled inner array (the earlier
    recursion) produced the reversed ``int[3][2]``. Only a direct ArrayType
    element extends the chain: an array of a typedef'd array
    (``typedef int row[3]; row m[2];``) keeps the alias name, ``row[2]``.
    """
    bounds: list[str] = []
    cur: Any = el
    while cur is not None and cur.tag == "ArrayType" and depth <= 10:
        bounds.append(_array_bound(cur))
        elem_id = cur.get("type", "")
        nxt = ctx.resolve(elem_id)
        if nxt is None or nxt.tag != "ArrayType":
            return type_name(ctx, elem_id, depth + 1) + "".join(bounds)
        cur = nxt
        depth += 1
    return "?" + "".join(bounds)


def _nameless_record_spelling(ctx: CastxmlParserContext, el: Any, tag: str) -> str:
    """Spell a record castxml emits with no ``name`` attribute at all.

    That is a closure type (a lambda) or another unnamed class local to its
    context; an anonymous ``struct { ... }`` member carries ``name=""``
    instead and is not spelled here. ``"?"`` -- the repository's "no
    evidence" sentinel -- would hide a type castxml did see: a function
    returning a lambda would read as an unresolved return, so neither a
    return-type change nor the unnamed-to-named transition could be
    reported. The spelling names the enclosing declaration, not a source
    line, so an unrelated edit that moves the lambda does not change it.
    """
    owner = ctx.resolve(el.get("context", ""))
    owner_name = owner.get("name", "") if owner is not None else ""
    spelled = f"(unnamed {tag.lower()})"
    return f"{owner_name}::{spelled}" if owner_name and owner_name != "::" else spelled


#: Declarator wrappers around a function, array or member type.
_DECLARATOR_TAGS = frozenset(
    {
        "PointerType",
        "ReferenceType",
        "RValueReferenceType",
        "CvQualifiedType",
        "ArrayType",
        "OffsetType",
    }
)


def adjusted_parameter_type_id(ctx: CastxmlParserContext, argument: Element) -> str:
    """Compiler-adjusted signature type, falling back to the old XML type."""
    adjusted = argument.get("adjusted_type")
    if adjusted and ctx.resolve(adjusted) is not None:
        return adjusted
    original = argument.get("type", "")
    node = ctx.resolve(original)
    seen: set[Element] = set()
    while node is not None and node not in seen:
        if node.tag == "CvQualifiedType":
            return node.get("type", original)
        if node.tag not in {"Typedef", "ElaboratedType"}:
            break
        seen.add(node)
        node = ctx.resolve(node.get("type", ""))
    return original


def pack_selected_type_name(
    ctx: CastxmlParserContext, type_id: str, depth: int = 0
) -> str:
    """Render a concrete pack selection for the resolved signature fact."""
    if depth > 10:
        return "?"
    node = ctx.resolve(type_id)
    if node is not None:
        rendered = _function_declarator_spelling(ctx, node, depth, pack_selection=True)
        if rendered is not None:
            return rendered
    return canonical_int_runs(type_name(ctx, type_id, depth))


def _function_declarator_spelling(
    ctx: CastxmlParserContext, el: Any, depth: int, *, pack_selection: bool = False
) -> str | None:
    """Render a callback or pointer-to-member with its full declarator.

    XML encodes a data member pointer as OffsetType, and a member function
    pointer as PointerType around MethodType. Both supply the owning class.
    A typedef stops the walk at its public alias spelling.
    """
    declarator = ""
    node = el
    group_for_array = False
    has_data_member = False
    for _ in range(12):
        if node is None or node.tag not in _DECLARATOR_TAGS:
            break
        tag = node.tag
        if tag == "PointerType":
            declarator = "*" + declarator
            group_for_array = True
        elif tag == "ReferenceType":
            declarator = "&" + declarator
            group_for_array = True
        elif tag == "RValueReferenceType":
            declarator = "&&" + declarator
            group_for_array = True
        elif tag == "OffsetType":
            owner = type_identities(ctx, node.get("basetype", ""))
            if not owner:
                return None
            declarator = f"{owner[0]}::*{declarator}"
            group_for_array = has_data_member = True
        elif tag == "CvQualifiedType":
            quals = " ".join(q for q in ("const", "volatile") if node.get(q) == "1")
            if quals:
                declarator = quals + (" " + declarator if declarator else "")
        else:  # ArrayType
            if group_for_array:
                declarator = f"({declarator})"
            declarator += _array_bound(node)
            group_for_array = False
        node = ctx.resolve(node.get("type", ""))
    else:
        return None
    if node is None:
        return None
    if node.tag not in {"FunctionType", "MethodType"}:
        if not has_data_member:
            return None
        base = type_name(ctx, node.get("id", ""), depth + 1)
        return f"{base} {declarator}"
    method_cv = ""
    if node.tag == "MethodType":
        owner = type_identities(ctx, node.get("basetype", ""))
        if not owner or not declarator.startswith("*"):
            return None
        declarator = f"{owner[0]}::{declarator}"
        method_cv = "".join(
            f" {q}" for q in ("const", "volatile") if node.get(q) == "1"
        )
    resolve = pack_selected_type_name if pack_selection else type_name
    ret = resolve(ctx, node.get("returns", ""), depth + 1)
    args = [
        resolve(ctx, adjusted_parameter_type_id(ctx, child), depth + 1)
        for child in node
        if child.tag == "Argument"
    ]
    if any(child.tag == "Ellipsis" for child in node):
        args.append("...")
    params = ", ".join(args) if args else "void"
    # castxml's own ``attributes`` (x86-32 conventions) wins; a convention it
    # dropped (GNU ``ms_abi``/``sysv_abi`` on x86-64) is joined from clang.
    attrs = (
        native_calling_convention(node)
        or (node.get("attributes") or "").strip()
        or ctx.function_type_cc.get(node.get("id", ""), "")
    )
    suffix = method_cv
    if pack_selection:
        suffix += {"lvalue": " &", "rvalue": " &&"}.get(
            node.get("ref_qualifier", ""), ""
        )
        if node.get("noexcept") == "1":
            suffix += " noexcept"
    if attrs:
        suffix += f" __attribute__(({attrs}))"
    if not declarator:
        return f"{ret} ({params}){suffix}"
    return f"{ret} ({declarator})({params}){suffix}"


#: Wrapper nodes whose referent is the same entity a slot names: walking
#: through them changes the spelling (``*``/``&``/``const``/``[N]``/an alias
#: name), never *which* record or enum is meant.
_IDENTITY_TRANSPARENT_TAGS = frozenset(
    {
        "PointerType",
        "ReferenceType",
        "RValueReferenceType",
        "CvQualifiedType",
        "ElaboratedType",
        "ArrayType",
        "Typedef",
        "AtomicType",
        "PackIndexingType",
    }
)


def type_identities(ctx: CastxmlParserContext, id_: str) -> tuple[str, ...]:
    """The exact identity of the record/enum a type slot resolves to.

    ``type_name`` renders a slot as its bare source spelling -- ``Cache *``
    -- which cannot say *which* ``Cache`` when ``ns1::Cache`` and
    ``ns2::Cache`` both exist. castxml's type graph already answers that:
    the slot's id leads, through pointer/reference/cv/array/typedef wrapper
    nodes, to one concrete ``Struct``/``Class``/``Union``/``Enumeration``
    element, whose qualified name is computed by the same
    :func:`qualified_type_name` the record/enum parsers stamp on
    ``RecordType.qualified_name``/``EnumType.qualified_name`` -- so the
    identity matches that model entry exactly, by construction.

    Returns ``()`` when the slot names no record/enum (a fundamental type,
    a function type, an unresolved id, the depth cap), which is a captured
    answer, distinct from the ``None`` a backend that never looked records.
    A global-scope record has no qualified name; its bare name *is* its
    identity, matching ``_record_exact_identities``'s ``qualified_name or
    name``. An anonymous record reached through a ``typedef`` takes the
    nearest crossed alias's name -- the ``override_name`` ``records.
    parse_types`` builds that record under (``typedef struct { ... } Foo``);
    with no alias crossed it has no stable name, and yields nothing rather
    than a location-bearing placeholder. Should the two ever pick different
    aliases of one anonymous body, the identity names no record and the
    consumer simply finds nothing to confirm -- a miss, never a wrong match.

    Deliberately does not descend into template arguments: an
    instantiation's own element is the identity this slot names; its
    arguments are reached through that record's own fields and bases, which
    carry identities of their own.
    """
    cur = ctx.resolve(id_) if id_ else None
    alias = ""
    for _ in range(16):
        if cur is None:
            return ()
        tag = cur.tag
        if tag in _IDENTITY_TRANSPARENT_TAGS:
            if tag == "Typedef":
                alias = cur.get("name", "")
            inner = cur.get("type", "")
            cur = ctx.resolve(inner) if inner else None
            continue
        if tag in ("Struct", "Class", "Union", "Enumeration"):
            if cur.get("name") == FLOAT128_STANDIN:
                return ()  # a fundamental type: no record identity
            leaf = _strip_anonymous_type_location(cur.get("name", ""))
            if not leaf and tag != "Enumeration":
                leaf = alias
            if not leaf:
                return ()
            return (record_spelling(ctx, cur, leaf),)
        return ()
    return ()


def member_pointer_owner(ctx: CastxmlParserContext, type_id: str) -> str | None:
    """Read the member-pointer owner through at most one pointer or reference."""
    node = ctx.resolve(type_id)
    indirect = False
    for _ in range(16):
        if node is None:
            return None
        if node.tag in {"Typedef", "ElaboratedType", "CvQualifiedType"}:
            node = ctx.resolve(node.get("type", ""))
            continue
        if node.tag in {"ReferenceType", "RValueReferenceType"}:
            if indirect:
                return None
            indirect = True
            node = ctx.resolve(node.get("type", ""))
            continue
        if node.tag == "PointerType":
            target = ctx.resolve(node.get("type", ""))
            if target is None:
                return None
            if target.tag != "MethodType":
                if indirect:
                    return None
                indirect = True
                node = target
                continue
            node = target
        elif node.tag != "OffsetType":
            return None
        owner = type_identities(ctx, node.get("basetype", ""))
        return owner[0] if owner else None
    return None


def cv_qualifies_pointer_value(ctx: CastxmlParserContext, type_id: str) -> bool:
    """True if a ``CvQualifiedType`` wrapping *type_id* qualifies a
    pointer/reference VALUE rather than pointee data.

    Deliberately does NOT follow ``Typedef``/``ElaboratedType`` aliasing
    (Codex review): the clang backend's type spelling is clang's own
    ``qualType`` pretty-print, taken verbatim rather than re-derived —
    and clang's printer does not "see through" a typedef to relocate a
    qualifier after an implicit, textually-absent ``*`` either. For
    ``typedef int *IntPtr; volatile IntPtr x;``, clang spells it
    ``"volatile IntPtr"`` (prefix), not ``"IntPtr volatile"``. Following
    the typedef here to detect the aliased pointer and render a suffix
    would make castxml diverge from clang specifically on this case,
    even though both agreed (by prefixing) before this qualifier-suffix
    fix existed. Since the alias name itself carries no visible ``*``/
    ``&`` to move a qualifier around, there is no real prefix-vs-suffix
    ambiguity to resolve for it anyway (unlike a directly-spelled
    pointer) — only a DIRECT wrap is unambiguous and worth fixing.
    """
    el = ctx.resolve(type_id)
    if el is None:
        return False
    return el.tag in ("PointerType", "ReferenceType", "RValueReferenceType")


def type_alignment_bits(
    ctx: CastxmlParserContext, id_: str, depth: int = 0
) -> int | None:
    """Natural (computed) alignment in bits for a type id, if castxml exposes it.

    Unlike a Variable's own explicit ``align`` attribute (see
    ``parse_variables``), this walks through cv-qualifiers, typedefs,
    elaborated types, and arrays to the nearest type node with ``align``.
    CastXML populates it with the compiler's computed alignment, as trusted
    by ``build_record_type`` for records. ``ArrayType`` carries no ``align``/``size``
    of its own (confirmed empirically: an array's alignment is always its
    element type's) — recursing into its ``type`` is required, not just
    an optimization, or every exported array global would silently fall
    back to the same address-derived false-positive risk this method
    exists to close for scalars. Used as declared-alignment corroboration
    evidence for a plain variable with no explicit override, so
    ``_check_object_alignment_reduced`` isn't left with two ``None``s
    (and therefore no corroboration at all) for the overwhelming majority
    of exported globals that never carry an explicit alignment
    attribute.
    """
    if depth > 10 or not id_:
        return None
    el = ctx.resolve(id_)
    if el is None:
        return None
    align = _optional_int_attr(el, "align")
    if align is not None:
        return align
    if el.tag in ("CvQualifiedType", "Typedef", "ElaboratedType", "ArrayType"):
        return type_alignment_bits(ctx, el.get("type", ""), depth + 1)
    return None


def _optional_int_attr(el: Any, attr: str) -> int | None:
    raw = el.get(attr)
    return int(raw) if raw and raw.isdigit() else None


def resolve_cv_restrict(
    ctx: CastxmlParserContext, id_: str, depth: int = 0
) -> tuple[bool, bool, bool]:
    """Whether *id_*'s own (top-level) qualification is const/volatile/restrict.

    Walks the real XML type chain rather than pattern-matching the
    rendered ``type_name`` spelling: a field or parameter declared
    through a ``Typedef`` whose target is itself cv-qualified (``typedef
    const int T; struct S { T x; };``) renders as the bare alias name
    ("T"), so a regex over the spelling can never see the qualifier
    behind it (Codex review, PR #582). ``ElaboratedType`` is followed for
    the same reason ``type_name`` follows it. A further ``CvQualifiedType``
    or ``Typedef`` reached *through* one already-seen ``CvQualifiedType``
    combines in (rare, but e.g. two typedefs each adding one qualifier);
    any other tag (``PointerType`` chief among them) stops the walk so a
    *pointee*'s qualification is never attributed to the pointer/field
    itself — ``const int *`` is a non-const pointer to const int, not a
    const pointer.
    """
    if depth > 20 or not id_:
        return (False, False, False)
    el = ctx.resolve(id_)
    if el is None:
        return (False, False, False)
    if el.tag == "CvQualifiedType":
        const = el.get("const") == "1"
        volatile = el.get("volatile") == "1"
        restrict = el.get("restrict") == "1"
        inner_const, inner_volatile, inner_restrict = resolve_cv_restrict(
            ctx, el.get("type", ""), depth + 1
        )
        return (
            const or inner_const,
            volatile or inner_volatile,
            restrict or inner_restrict,
        )
    if el.tag in ("Typedef", "ElaboratedType"):
        return resolve_cv_restrict(ctx, el.get("type", ""), depth + 1)
    return (False, False, False)


def is_global_scope(ctx: CastxmlParserContext, el: Any) -> bool:
    """True if *el*'s immediate lexical context is the root ``::``
    namespace — i.e. not nested in any namespace or class.

    Every function-like element carries a ``context`` id; the file-level
    root ``Namespace`` element is the one with no ``context`` of its own
    (``name="::"``). A missing/unresolvable ``context`` is treated as
    global too (conservative default matching this function's callers,
    which only need to positively rule out namespace/class nesting).
    """
    ctx_id = el.get("context", "")
    if not ctx_id:
        return True
    context_el = ctx.resolve(ctx_id)
    if context_el is None:
        return True
    return context_el.tag == "Namespace" and not context_el.get("context")


def qualified_type_name(
    ctx: CastxmlParserContext, el: Any, leaf_name: str | None = None
) -> str | None:
    """Namespace/enclosing-class-qualified name for a Struct/Class/Union
    element, or ``None`` if already at global scope (cycle/depth cap hit).
    Walks castxml's ``context`` chain, prepending each ancestor's name,
    stopping at the root ``Namespace``. Used only where a real namespace
    path is required (internal-leak detection, SYCL-queue param
    matching); ``RecordType.name`` stays bare (see model.py).
    """
    segments: list[str] = []
    records: set[int] = set()  # indices (pre-reverse) of record segments
    seen_ids: set[str] = set()
    cur = el
    for _ in range(16):
        ctx_id = cur.get("context", "")
        if not ctx_id or ctx_id in seen_ids:
            break
        seen_ids.add(ctx_id)
        parent = ctx.resolve(ctx_id)
        if parent is None:
            break
        if parent.tag == "Namespace":
            pname = parent.get("name", "")
            if pname and pname != "::":
                segments.append(pname)
            cur = parent
            continue
        if parent.tag in ("Struct", "Class", "Union"):
            pname = _strip_anonymous_type_location(parent.get("name", ""))
            if pname:
                records.add(len(segments))
                segments.append(pname)
            cur = parent
            continue
        break
    leaf = _strip_anonymous_type_location(
        leaf_name if leaf_name is not None else el.get("name", "")
    )
    if not segments or not leaf:
        return None
    return clang_record_spelling(ctx, el, segments, records, leaf)


def record_spelling(ctx: CastxmlParserContext, el: Any, leaf: str) -> str:
    """The record's full name as clang spells it, a global-scope
    specialization's defaulted arguments included."""
    return qualified_type_name(ctx, el, leaf_name=leaf) or (
        complete_specialization_leaf(ctx, [], leaf)
    )


def pointer_depth(ctx: CastxmlParserContext, id_: str, depth: int = 0) -> int:
    """Count pointer nesting depth: T=0, T*=1, T**=2, etc."""
    # Memoized by id alone, same rationale/safety as type_name above.
    cached = ctx.pointer_depth_cache.get(id_)
    if cached is not None:
        return cached
    result = pointer_depth_uncached(ctx, id_, depth)
    if depth <= 10:
        ctx.pointer_depth_cache[id_] = result
    return result


def pointer_depth_uncached(ctx: CastxmlParserContext, id_: str, depth: int = 0) -> int:
    if depth > 10:
        return 0
    el = ctx.resolve(id_)
    if el is None:
        return 0
    if el.tag == "PointerType":
        target_id = el.get("type", "")
        target = ctx.resolve(target_id)
        if target is not None and target.tag == "MethodType":
            return 0  # This pointer node encodes the member pointer itself.
        return 1 + pointer_depth(ctx, target_id, depth + 1)
    if el.tag in ("CvQualifiedType", "Typedef", "ElaboratedType"):
        return pointer_depth(ctx, el.get("type", ""), depth + 1)
    if el.tag == "Unimplemented" and (
        shape := pointer_to_function_or_fixed_array(ctx.vector_spellings.get(id_))
    ):
        return shape[1]
    return 0


def top_level_param_kind(
    ctx: CastxmlParserContext, id_: str, depth: int = 0
) -> ParamKind:
    """*id_*'s own top-level indirection kind: value/pointer/reference/
    rvalue-reference, straight from castxml's real type-graph structure.

    Like :func:`pointer_depth_uncached`, this unwraps qualifiers and aliases.
    CastXML can represent a qualified alias name with an additional
    ``ElaboratedType`` node. The underlying kind distinguishes ``PointerType`` from
    ``ReferenceType``/``RValueReferenceType`` -- the same distinction
    ``dwarf_snapshot.py``'s own ``_process_param`` already makes from
    ``DW_TAG_reference_type``/``DW_TAG_rvalue_reference_type``. Structural,
    not a spelling heuristic (unlike the clang backend's own ``_param_kind``,
    which has only the rendered ``qualType`` string to work from): castxml's
    type graph names the node kind directly, the same way
    :func:`cv_qualifies_pointer_value` already reads it.

    Before this function existed, castxml never populated ``Param.kind`` at
    all -- every parameter, pointer or not, read the dataclass's own resting
    ``ParamKind.VALUE`` (see ``the stale 'param_kind' fact family (model.snapshot_reliability)``).
    """
    if depth > 10 or not id_:
        return ParamKind.VALUE
    el = ctx.resolve(id_)
    if el is None:
        return ParamKind.VALUE
    if el.tag in {"PointerType", "OffsetType"}:
        return ParamKind.POINTER
    if el.tag == "ReferenceType":
        return ParamKind.REFERENCE
    if el.tag == "RValueReferenceType":
        return ParamKind.RVALUE_REF
    if el.tag in ("CvQualifiedType", "Typedef", "ElaboratedType"):
        return top_level_param_kind(ctx, el.get("type", ""), depth + 1)
    return ParamKind.VALUE


def _cv_type_spelling(ctx: CastxmlParserContext, el: Any, depth: int) -> str:
    inner_id = el.get("type", "")
    base = type_name(ctx, inner_id, depth + 1)
    # castxml's CvQualifiedType also carries `volatile`; only `const`
    # was read here previously, so a volatile-qualified type's name
    # silently dropped it instead of just missing a dedicated
    # attribute (unlike the genuinely-unmodelable Atomic case below).
    # Order matches the "const volatile" spelling convention already
    # used by the DWARF backend's own qualifier stripping
    # (dwarf_snapshot._strip_type_decorators).
    #
    # Deliberately NOT `restrict` here (Codex review, PR #582):
    # unlike const/volatile — which are real signature-level
    # qualifiers on a pointee position and participate in mangling —
    # `restrict` has zero ABI/mangling effect and is already tracked
    # as its own compatible-classified fact (Param.is_restrict /
    # PARAM_RESTRICT_CHANGED, populated in parse_function_params
    # via resolve_cv_restrict below). Folding it into the generic
    # type-name spelling would make a restrict-only parameter change
    # look like an ordinary type mismatch and misfire the BREAKING
    # ``FUNC_PARAMS_CHANGED`` generic-type-diff path instead of the
    # dedicated compatible one.
    quals = [
        q
        for q, attr in (("const", "const"), ("volatile", "volatile"))
        if el.get(attr) == "1"
    ]
    if not quals:
        return base
    qual_str = " ".join(quals)
    # A CvQualifiedType directly wrapping a Pointer/Reference type
    # qualifies the pointer/reference VALUE itself (`int *
    # volatile`), not what it points to (`volatile int *`) — two
    # genuinely different declarations that a plain prefix always
    # collapsed to the identical spelling (G28 "known, deferred
    # limitation": confirmed via CodeRabbit review, PR #582). Render
    # the value-qualifier as a suffix instead, matching the "T *
    # const" convention cv_qualifiers_only_differ/
    # canonicalize_type_name already treat as canonical for this
    # case. A pointee-position qualifier (`const int *` —
    # PointerType wrapping CvQualifiedType) is unaffected: this
    # branch never sees it, since it fires from the CvQualifiedType
    # side, not the PointerType side. Deliberately NOT extended
    # through Typedef/ElaboratedType aliasing — see
    # cv_qualifies_pointer_value's docstring (Codex review): the
    # clang backend takes clang's own `qualType` spelling verbatim,
    # which does not relocate a qualifier through an alias either,
    # so doing so here would newly diverge from clang on that case.
    if cv_qualifies_pointer_value(ctx, inner_id):
        return f"{base} {qual_str}"
    return f"{qual_str} {base}"


def underlying_type_name(ctx: CastxmlParserContext, id_: str, depth: int = 0) -> str:
    """Follow typedef chains to the concrete base type name.

    Shared by enum-underlying-type resolution (``enums.parse_enums``) and
    typedef resolution (``dumper_castxml_typedefs.parse_typedefs``) alike —
    not entity-specific, which is why it lives here rather than in
    ``enums.py``.
    """
    if depth > 20:
        return "?"
    el = ctx.resolve(id_)
    if el is None:
        return "?"
    if el.tag == "Typedef":
        return underlying_type_name(ctx, el.get("type", ""), depth + 1)
    if el.tag == "CvQualifiedType":
        # Canonical typedef targets expand aliases even underneath a qualifier.
        # Keep ordinary declarations spelled as written in type_name().
        inner_id = el.get("type", "")
        inner = ctx.resolve(inner_id)
        if inner is not None and inner.tag == "Typedef":
            qualified = Element(el.tag, el.attrib)
            for _ in range(20 - depth):
                if inner is None or inner.tag not in {"Typedef", "CvQualifiedType"}:
                    break
                if inner.tag == "CvQualifiedType":
                    for qualifier in ("const", "volatile", "restrict"):
                        if inner.get(qualifier) == "1":
                            qualified.set(qualifier, "1")
                inner_id = inner.get("type", "")
                inner = ctx.resolve(inner_id)
            else:
                return "?"
            qualified.set("type", inner_id)
            return _function_declarator_spelling(
                ctx, qualified, depth
            ) or _cv_type_spelling(ctx, qualified, depth)
    return type_name(ctx, id_)
