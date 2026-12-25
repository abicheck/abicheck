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

"""Function-entity parsing for the castxml backend (ADR-061 D9).

Second entity module split out of ``_CastxmlParser`` proper, after
``enums.py``. Reads ``ctx.function_els`` — populated once by
:meth:`~.context.CastxmlParserContext.build_id_map` — plus ``ctx.record_els``
(for hidden-friend resolution) and produces ``Function`` model objects,
using the shared location/type-resolution modules in this package for
everything below the function-entity level. Creates no policy finding and
resolves nothing global; ``dumper_castxml.py`` still owns opening the
castxml document and driving ``build_id_map()``.

``qualified_name``/``decl_is_public``/``visibility``/``access_level`` are
NOT here even though ``parse_functions`` needs all four: each is also read
by variable/constant/typedef parsing (still in ``dumper_castxml.py``), so
per this package's own "shared across entity kinds" rule (see
``location.py``'s docstring) they live in ``location.py`` instead, the same
way ``underlying_type_name`` lives in ``type_resolution.py`` rather than
``enums.py`` because typedef resolution reads it too.
"""

from __future__ import annotations

import re
from xml.etree.ElementTree import Element

from ....model import AccessLevel, Fact, Function, Param
from ....model.header_spelling import FunctionSpelling, SpellingChoice
from ....model.header_surface_inputs import ExportLookup, SpellingLookup
from ....model.identity import entity_id_for_function
from ....model.source_contract_evidence import CASTXML_CONVERSION_SPECIFIER
from ...header_binding import bind_export, bind_spelling
from ..member_kind import castxml_member_kind
from .abi_fundamental import castxml_type_abi_fact
from .callback_noexcept import callback_parameter_evidence
from .calling_convention import (
    contract_attributes_with_source as _contract_attributes_with_source_cc,
)
from .clang_semantics_join import function_decl_key, special_member_key
from .context import VIRTUAL_CAPABLE_TAGS, CastxmlParserContext
from .cxx_header_evidence import cxx_only_files
from .declaration_links import ASM_LABEL_ATTR
from .deduced_returns import deduced_return_id
from .deleted_comparison_join import restore_deleted_declarations
from .duplicate_declarations import collapse_benign_duplicates, key_sharing_indexes
from .explicit_instantiation import castxml_explicit_instantiation_fact
from .internal_linkage_keys import separate_shared_static_keys
from .location import (
    access_level,
    decl_is_public,
    decl_is_system_dependency,
    deprecation_marker as _deprecation_marker,
    enclosing_class_qualified_name,
    is_builtin_element,
    qualified_name,
    source_line_has_explicit,
)
from .names import (
    SYNTHETIC_CTOR_KEY_PREFIX,
    _parse_vtable_index,
    _ref_qualifier_from_mangled,
)
from .out_of_line_inline import declared_inline_out_of_line
from .pack_index_parameters import pack_index_parameter_type, pack_index_return_type
from .return_by_value import castxml_return_by_value_fact, parameter_call_trait
from .scope import scope_path
from .transfer_constructors import transfer_constructor_key
from .type_resolution import (
    adjusted_parameter_type_id,
    is_global_scope,
    member_pointer_owner,
    param_is_va_list,
    pointer_depth,
    resolve_cv_restrict,
    top_level_param_kind,
    type_identities,
    type_name,
)


def build_hidden_friend_ids(ctx: CastxmlParserContext) -> dict[str, str]:
    """Map function ids to the qualified name of their befriending class.

    castxml emits an in-class ``friend`` declaration as a separate
    ``Function`` / ``Method`` / ``OperatorFunction`` element at namespace
    scope, and records the link from the class via a ``befriending``
    attribute on the ``Class`` / ``Struct`` element — a whitespace-
    separated list of ids. We resolve those ids so we can mark the
    corresponding ``Function`` objects as hidden friends downstream, and
    also record *which class* befriended each one (``hidden_friend_owner``)
    so surface classification can key demotion off the owner's header
    origin instead of unconditionally retaining every hidden-friend finding
    regardless of whether the owner lives in a system/private header.

    The same free function can legitimately be befriended by more than
    one class (e.g. one comparison operator declared as a friend inside
    two distinct types). ``Function.hidden_friend_owner`` holds only a
    single owner, so when ids collide, a public owner always wins and,
    once recorded, is never displaced by a later private/system one —
    never let a public ADL function look privately-owned only because a
    different, non-public befriending class happened to be visited last
    (Codex review).
    """
    owner_by_id: dict[str, str] = {}
    owner_is_public_by_id: dict[str, bool] = {}
    for el in ctx.record_els:
        if el.tag not in ("Class", "Struct", "Union"):
            continue
        befriending = el.get("befriending", "")
        if not befriending:
            continue
        owner_name = qualified_name(ctx, el)
        is_public = decl_is_public(ctx, el)
        for fid in befriending.split():
            if not fid:
                continue
            if fid not in owner_by_id or (is_public and not owner_is_public_by_id[fid]):
                owner_by_id[fid] = owner_name
                owner_is_public_by_id[fid] = is_public
    return owner_by_id


def _decl_scope(ctx: CastxmlParserContext, el: Element) -> str:
    """The qualified name of *el*'s enclosing namespace or class ("" at
    global scope), for the clang join's target-independent key."""
    parent = ctx.id_map.get(el.get("context", ""))
    if parent is None or parent.get("name") in (None, "", "::"):
        return ""
    return qualified_name(ctx, parent)


def function_display_name(ctx: CastxmlParserContext, el: Element) -> str:
    """Resolve a function element's display name, synthesizing/normalizing
    operator forms."""
    # castxml emits user-defined conversion operators as <Converter>
    # rather than <Method>. They carry mangled names (unlike
    # constructors), `const`/`virtual`/`explicit` qualifiers, and an
    # implicit empty name (which we synthesize as `operator <T>`).
    name = el.get("name", "")
    if not name and el.tag == "Converter":
        # Synthesize a stable display name for conversion operators.
        ret_id = el.get("returns", "")
        ret_type_for_name = type_name(ctx, ret_id) if ret_id else "?"
        name = f"operator {ret_type_for_name}"
    if name and el.tag == "Destructor":
        # castxml's <Destructor name="..."> is the bare CLASS name (e.g.
        # "Base1"), identical to its own Constructor's — unlike clang's
        # `-ast-dump=json`, which already names a CXXDestructorDecl
        # "~Base1" (confirmed against a live clang 18 dump; Phase 2
        # parity gate, PR #582). Synthesizing the same "~ClassName" form
        # here both matches clang's convention and gives
        # function_mangled_name's no-mangled-name fallback (`return
        # name`) a key that can never collide with the class's own
        # constructor/type entries.
        name = f"~{name}"
    # castxml emits operator name as the bare symbol (e.g. "==", "+").
    # Normalize to the canonical "operator==" form for readability and
    # to match how the rest of the pipeline (and human reports)
    # refer to operator overloads.
    if (
        name
        and el.tag in ("OperatorFunction", "OperatorMethod")
        and not name.startswith("operator")
    ):
        name = f"operator{name}"
    return name


def ctor_param_identity_type(ctx: CastxmlParserContext, type_id: str) -> str:
    """Type spelling for a synthesized constructor identity key: like
    ``type_name``, but with at most one OUTERMOST ``CvQualifiedType``
    layer removed.

    A top-level cv-qualifier — one directly wrapping the parameter's own
    type, whether that type is by-value (``volatile int``) or a pointer
    VALUE itself (``int * volatile``, i.e. ``CvQualifiedType`` directly
    wrapping ``PointerType``) — participates in neither real Itanium
    mangling nor overload identity, so it must not change the
    synthesized key either (Codex review, PR #582). A POINTEE-position
    qualifier (``const int *`` — ``PointerType`` wrapping
    ``CvQualifiedType``) is NOT touched: that one genuinely does
    distinguish two overloads and would mangle differently, so it must
    keep contributing to the key. This can't be done by pattern-matching
    the rendered ``type_name`` string (both cases can render
    identically, e.g. ``"volatile int*"`` for either a volatile pointer
    VALUE or a pointer to volatile int) — only the real XML structure
    tells them apart: only strip when the type id itself resolves
    directly to a ``CvQualifiedType`` element.
    """
    el = ctx.resolve(type_id)
    if el is not None and el.tag == "CvQualifiedType":
        return type_name(ctx, el.get("type", ""))
    return type_name(ctx, type_id)


def parse_function_params(
    ctx: CastxmlParserContext, el: Element
) -> tuple[list[Param], bool, list[str]]:
    """Collect a function element's parameters, whether it is
    C-variadic, and each parameter's ctor-identity-key type spelling
    (mirrors ``params`` positionally; see ``ctor_param_identity_type``).
    """
    params: list[Param] = []
    ctor_identity_types: list[str] = []
    is_variadic = False
    function_id = el.get("id")
    for arg in el:
        if arg.tag == "Argument":
            p_name = arg.get("name", "")
            p_type_id = arg.get("type", "")
            abi_type_id = adjusted_parameter_type_id(ctx, arg)
            p_type = type_name(ctx, p_type_id)
            callback_spec = (
                ctx.clang_semantics.callback_noexcept.get(
                    f"{function_id}:{len(params)}"
                )
                if ctx.clang_semantics.callback_noexcept
                else None
            )
            suffix, observed, alias, reference, member_value = (
                callback_parameter_evidence(callback_spec)
            )
            p_depth = pointer_depth(ctx, abi_type_id)
            _, _, p_restrict = resolve_cv_restrict(ctx, p_type_id)
            # CastXML preserves a default expression when the declaration has one.
            identities = type_identities(ctx, abi_type_id)
            params.append(
                Param(
                    name=p_name,
                    type=p_type + suffix,
                    callback_noexcept_observed=observed,
                    resolved_callable_type=alias,
                    resolved_member_pointer_reference=reference,
                    resolved_member_pointer_type=member_value,
                    member_pointer_owner=member_pointer_owner(ctx, abi_type_id),
                    # See top_level_param_kind's own docstring: real,
                    # structural evidence from castxml's type graph, not a
                    # spelling heuristic. Previously never set at all, so
                    # every parameter read the dataclass's own resting
                    # ParamKind.VALUE regardless of its real spelling (see
                    # the stale 'param_kind' fact family (model.snapshot_reliability)).
                    kind=top_level_param_kind(ctx, abi_type_id),
                    pointer_depth=p_depth,
                    default=arg.get("default"),
                    # restrict has no ABI/mangling effect (unlike
                    # const/volatile) — tracked as its own compatible-
                    # classified fact via the dedicated param_restrict
                    # detector rather than folded into `type` (see
                    # type_name's CvQualifiedType handling above).
                    is_restrict=p_restrict,
                    is_va_list_fact=Fact.present(param_is_va_list(ctx, arg)),
                    type_identities_fact=Fact.present(identities),
                    trivial_for_calls_fact=parameter_call_trait(
                        ctx, abi_type_id, identities
                    ),
                    type_abi_fact=castxml_type_abi_fact(ctx, abi_type_id),
                )
            )
            ctor_identity_types.append(ctor_param_identity_type(ctx, abi_type_id))
        elif arg.tag == "Ellipsis":
            # Trailing C ellipsis (...) — the function is variadic.
            is_variadic = True
    return params, is_variadic, ctor_identity_types


def function_mangled_name(
    el: Element,
    name: str,
    ctor_identity_types: list[str],
    raw_mangled: str,
    qualified_scope: str = "",
) -> str:
    """Pick the snapshot key for a function: mangled name, ctor synthesis, or plain name."""
    if raw_mangled:
        return raw_mangled
    if el.tag == "Constructor":
        # CastXML may omit constructor mangled names even for public
        # user-declared overloaded constructors.  Using the bare class
        # name would collapse all overloads in AbiSnapshot.function_map,
        # hiding constructor additions such as case111.  Synthesize a
        # deterministic internal identity from the display name and
        # normalized parameter types; it is intentionally not an ABI
        # symbol, only a stable snapshot key for source-level overloads.
        # ctor_identity_types (not the raw Param.type strings) drops a
        # TOP-LEVEL cv qualifier the same way real Itanium mangling
        # would — see ctor_param_identity_type's docstring: without it,
        # a layout-neutral declaration change like ``Widget(int)`` ->
        # ``Widget(volatile int)`` (by-value) or ``Widget(int*)`` ->
        # ``Widget(int* volatile)`` (the pointer VALUE itself, not its
        # pointee) produced two different synthetic keys, so the diff
        # engine saw a removed + added constructor instead of the same
        # overload reaching the cv-neutral param comparison (Codex
        # review, PR #582).
        #
        # Use the fully-qualified enclosing class name (falling back to
        # the bare *name* only if it couldn't be resolved), not just the
        # bare class name: two public classes with the same leaf name in
        # different namespaces (``ns1::Foo``/``ns2::Foo``) would
        # otherwise synthesize the identical key, silently colliding in
        # ``AbiSnapshot.function_map`` — one class's constructor
        # additions/removals then went undetected, "first-wins" (Codex
        # review, PR #582). A non-namespaced class's qualified name is
        # just its bare name, so this is a no-op for the common case.
        scope = qualified_scope or name
        param_sig = ",".join(ctor_identity_types)
        return f"{SYNTHETIC_CTOR_KEY_PREFIX}{scope}({param_sig})"
    if el.tag == "Destructor" and qualified_scope:
        # Same namespace-collision reasoning as above, applied to the
        # destructor's synthesized "~ClassName" key: qualify it as
        # "~ns::Class" instead of bare "~Class". The leading "~" is
        # preserved (is_synthetic_dtor_key() checks for it), and a
        # non-namespaced class again collapses to the pre-existing
        # "~Class" form.
        return f"~{qualified_scope}"
    return name  # C functions: use plain name


def function_source_location(
    ctx: CastxmlParserContext, el: Element
) -> tuple[str | None, Element | None]:
    """Resolve a function element's ``file:line`` source location and Location element."""
    # CastXML may store source location two ways:
    #   1. Directly as ``file``/``line`` attributes on the declaration
    #      element (modern compound-attribute form).
    #   2. As ``location="loc1"`` referencing a separate ``Location``
    #      element in the id map (legacy form).
    # Try direct attrs first, then fall back to the id-map lookup so
    # both formats are supported without losing source_location info.
    file_id = el.get("file", "")
    line = el.get("line", "")
    loc_el: Element | None = None
    if not (file_id and line):
        loc_id = el.get("location", "")
        loc_el = ctx.id_map.get(loc_id) if loc_id else None
        if loc_el is not None:
            file_id = loc_el.get("file", "")
            line = loc_el.get("line", "")
    file_el = ctx.id_map.get(file_id) if file_id else None
    fname = file_el.get("name", "") if file_el is not None else ""
    source_loc = f"{fname}:{line}" if fname and line else None
    return source_loc, loc_el


def function_explicit_fact(
    ctx: CastxmlParserContext, el: Element, loc_el: Element | None
) -> Fact[bool | None]:
    """CastXML records evaluated constructor explicitness, but may omit it for converters."""
    if el.tag not in ("Constructor", "Converter"):
        return Fact.not_applicable()
    if el.get("explicit_condition") is not None and el.get("explicit") is None:
        # CastXML omits explicit=1 for a dependent or false condition.
        # Constructors used to treat this as an unconditional false.
        condition = el.get("explicit_condition", "").strip().strip("()").strip()
        if condition in {"true", "1", "false", "0"}:
            return Fact.present(condition in {"true", "1"})
        if el.get("mangled") or el.get("symbol"):
            # CastXML emits a symbol for a concrete declaration. Its resolved
            # false specifier has no explicit="1" attribute.
            return Fact.present(False)
        return Fact.not_collected("conditional explicitness has no resolved value")
    if el.tag == "Constructor" or el.get("explicit") is not None:
        return Fact.present(el.get("explicit") == "1")
    value = source_line_has_explicit(ctx, loc_el, el)
    if value is None:
        return Fact.not_collected(
            "conversion specifier could not be resolved from the declaration line",
            producer=CASTXML_CONVERSION_SPECIFIER,
        )
    return Fact.present(value, producer=CASTXML_CONVERSION_SPECIFIER)


def function_ref_qualifier(el: Element, mangled: str) -> str:
    """Derive the &/&& ref-qualifier from the refqual attribute or the mangling."""
    # C++ ref-qualifier: newer castxml emits refqual="lvalue"/"rvalue",
    # but released versions (≤0.6.x) omit the attribute entirely, so
    # fall back to the Itanium mangling — the qualifier is encoded as
    # R (&) / O (&&) right after the CV-qualifiers in <nested-name>.
    refqual_raw = el.get("ref_qualifier") or el.get("refqual") or ""
    return {"lvalue": "&", "rvalue": "&&"}.get(
        refqual_raw, ""
    ) or _ref_qualifier_from_mangled(mangled)


def function_exception_spec(ctx: CastxmlParserContext, el: Element) -> str:
    """Render a function element's dynamic exception specification, if any."""
    # Dynamic exception specification: castxml emits throw="" for
    # `throw()` and a space-separated type-id list for `throw(T...)`.
    # Absent attribute = no dynamic spec (captured as ""), keeping the
    # tri-state None for dumpers that cannot know.
    throw_attr = el.get("throw")
    if throw_attr is None:
        return ""
    if not throw_attr.strip():
        return "throw()"
    thrown = ", ".join(type_name(ctx, tid) for tid in throw_attr.split())
    return f"throw({thrown})"


def parse_function_element(
    ctx: CastxmlParserContext, el: Element, hidden_friend_owner_by_id: dict[str, str]
) -> Function | None:
    """Build a Function from a castxml function-like element, or None if filtered."""
    name = function_display_name(ctx, el)
    if not name:
        return None
    # Skip compiler built-ins and command-line synthetic declarations
    if is_builtin_element(ctx, el):
        return None
    # A namespace-scope function the compiler declared itself: a library
    # builtin (``__builtin_memcpy``) clang declares implicitly where an
    # implicit copy of an array member uses it, located at that record in the
    # user's header. No user wrote it and no library owes an export for it.
    if el.tag == "Function" and el.get("artificial") == "1":
        return None
    # castxml's own XML `mangled` attribute is always the pure, undecorated
    # Itanium spelling even under an explicit Darwin `--target=` (unlike
    # clang's own `-ast-dump=json` `mangledName`, which genuinely does
    # carry Darwin's extra linker-decoration underscore -- see
    # `model.name_decoration.macho_underscore.strip_darwin_itanium_decoration`'s
    # docstring) -- confirmed by direct experimentation, not assumed.
    # Deliberately NOT run through `name_decoration.macho.decode_itanium` here
    # the way the clang backend is: unlike clang's decoration, a castxml
    # `"__Z..."`-shaped mangled name is never platform decoration to begin
    # with, so stripping it unconditionally would corrupt the one real
    # case that shape CAN mean here -- an explicit, literal
    # ``asm("__Zfake")`` assembler-label declaration, which castxml
    # reports verbatim regardless of target (Codex review, fresh
    # evidence).
    raw_mangled = el.get("mangled", "")
    ret_id = deduced_return_id(ctx, el)
    ret_type = type_name(ctx, ret_id) if ret_id else "void"
    ret_ptr_depth = pointer_depth(ctx, ret_id) if ret_id else 0

    params, is_variadic, ctor_identity_types = parse_function_params(ctx, el)
    qualified_scope = (
        enclosing_class_qualified_name(ctx, el)
        if el.tag in ("Constructor", "Destructor")
        else ""
    )
    mangled = function_mangled_name(
        el, name, ctor_identity_types, raw_mangled, qualified_scope
    )

    # Real ELF export evidence overrides castxml's language-mode guess:
    # castxml ALWAYS emits a pseudo-Itanium `mangled` attribute, even for
    # a plain C function parsed in ambiguous/C++ mode (confirmed
    # empirically — the "C functions: use plain name" fallback in
    # function_mangled_name is otherwise dead code, since raw_mangled is
    # never actually empty). When that guessed mangling matches no real
    # exported symbol at all while the function's bare declared name
    # *is* a real export, that's strong, low-false-positive-risk
    # evidence the function actually has C linkage — a genuine C++
    # function's real compiled export would essentially never coincide
    # with its bare unqualified name. Use the bare name as the
    # canonical symbol identity instead (case141).
    #
    # Restricted to global-scope functions (context is the root ``::``
    # namespace): ``name`` is always castxml's bare leaf identifier —
    # for a *namespaced* C++ function (``ns::foo``), the same bare
    # leaf could coincidentally match an unrelated, genuinely-exported
    # plain C ``foo``, which would wrongly rewrite the namespaced
    # function's identity onto that unrelated export instead. A real
    # (possibly extern "C") function this override is meant to recover
    # is always declared at global scope.
    # Checks BOTH exported_dynamic and exported_static -- a C API observed
    # only through a static archive's own export set (a bare, unmangled
    # symbol) must recover the identical extern-"C" override a
    # dynamically-linked one gets; restricting this to exported_dynamic
    # alone left a static-archive-only C function's guessed C++ mangling
    # standing, disagreeing with both the archive's own observed symbol
    # and the clang producer's extern_c identity for the same declaration
    # (Codex review, PR #943). Mirrors the identical
    # exported_dynamic|exported_static union dumper_castxml.py's own
    # sibling variable-level override already uses.
    #
    # Deliberately NOT gated on ``mangled.startswith("_Z")`` (an earlier
    # revision was): that hard-coded the Itanium mangling prefix, so a
    # Windows CI leg's real MSVC-targeting castxml -- which decorates a
    # guessed C-linkage function with its own ``?...@@...`` prefix, never
    # Itanium's ``_Z`` -- silently never matched the condition at all,
    # leaving the bogus MSVC-decorated guess standing even though the
    # real export table already confirmed the bare name (confirmed via a
    # real Windows CI failure, Codex review, PR #943). Nothing else in
    # this condition is ABI-specific: `mangled not in
    # (exported_dynamic|exported_static)` already means "not itself a
    # real observed export" regardless of what guessed prefix produced
    # it, so dropping the prefix check makes this override recognize the
    # identical evidence on every mangling scheme castxml's underlying
    # compiler can guess, not just Itanium's.
    # ADR-097 step 3: the choice is the binding rule ``bind_spelling``; the
    # parser records both outcomes (``SpellingChoice``) so bind() can make it
    # for another export table without the AST.
    guessed = mangled
    labelled = el.get(ASM_LABEL_ATTR) == "1"
    spelling_lookup = SpellingLookup(
        guessed=guessed,
        bare_name=name,
        file=el.get("file", ""),
        candidate=el.tag == "Function" and not labelled and is_global_scope(ctx, el),
    )
    override = bind_spelling(spelling_lookup, ctx.exports, cxx_only_files(ctx))

    is_virtual = el.get("virtual") == "1"
    noexcept_re = re.search(r"noexcept", el.get("attributes", ""))
    effective_noexcept = el.get("effective_noexcept")
    vtable_index = _parse_vtable_index(el.get("vtable_index")) if is_virtual else None

    # Detect extern "C": explicit extern attribute OR no mangled name (C
    # linkage); the bare-name spelling below is extern "C" too. castxml also
    # omits the mangled name of a C++ file-scope static, which is not C.
    unmangled_static = (
        ctx.is_cxx
        and not raw_mangled
        and el.tag == "Function"
        and el.get("static") == "1"
    )
    linkage = el.get("language_linkage")
    base_extern_c = (
        linkage == "C"
        if linkage in {"C", "C++"}
        else el.get("extern") == "1"
        or (not raw_mangled and el.tag == "Function" and not unmangled_static)
    )

    source_loc, loc_el = function_source_location(ctx, el)
    decl_key = function_decl_key(
        _decl_scope(ctx, el), name, len(params), el.get("const") == "1"
    )
    transfer_key = (
        transfer_constructor_key(qualified_scope, [p.type for p in params])
        if el.tag == "Constructor" and all(p.default is not None for p in params[1:])
        else ""
    )
    is_const = el.get("const") == "1"
    is_volatile = el.get("volatile") == "1"
    file_name = (source_loc or "").rsplit(":", 1)[0]

    def spelled(spelling: str, is_extern_c: bool) -> FunctionSpelling:
        """The fields that follow from the recorded spelling."""
        noexcept = (
            effective_noexcept == "1"
            if effective_noexcept in {"0", "1"}
            else ctx.clang_semantics.function_noexcept(
                (
                    raw_mangled,
                    spelling,
                    transfer_key,
                    special_member_key(el.tag, qualified_scope, params),
                    decl_key,
                ),
                file_name,
                bool(noexcept_re),
                artificial=el.get("artificial") == "1",
                destructor=el.tag == "Destructor",
            )
        )
        ref_qualifier = function_ref_qualifier(el, spelling)
        return FunctionSpelling(
            mangled=spelling,
            is_extern_c=is_extern_c,
            is_noexcept=noexcept,
            ref_qualifier=ref_qualifier,
            resolved_pack_index_return=pack_index_return_type(
                ctx, ret_id, symbol=name if is_extern_c and spelling == name else ""
            )
            if ctx.has_pack_index_types
            and (
                (is_extern_c and is_global_scope(ctx, el))
                or (
                    not is_extern_c and el.tag in {"Function", "Method"} and raw_mangled
                )
            )
            else None,
            param_pack_index_types=tuple(
                pack_index_parameter_type(ctx, arg.get("type", ""))
                for arg in el
                if arg.tag == "Argument"
            )
            if is_extern_c and ctx.has_pack_index_types
            else None,
            # ADR-063 Phase 2. castxml ALWAYS emits a pseudo-Itanium `mangled`
            # attribute, even for a plain C function, so a genuine mangling
            # is only offered when this element's own linkage says it is
            # one -- otherwise the C-linkage case routes through
            # `is_extern_c`, the same order
            # `finding_identity.resolve_function_identity` applies.
            entity_id=entity_id_for_function(
                scope_path(ctx, el),
                name,
                mangled_name=None if is_extern_c or unmangled_static else spelling,
                is_extern_c=is_extern_c,
                param_types=tuple(p.type for p in params),
                is_const=is_const,
                is_volatile=is_volatile,
                ref_qualifier=ref_qualifier,
                is_variadic=is_variadic,
            ),
        )

    as_guessed = spelled(guessed, base_extern_c)
    if spelling_lookup.candidate and guessed != name:
        as_bare = spelled(name, True)
        ctx.last_spelling_choice = SpellingChoice(spelling_lookup, as_guessed, as_bare)
    chosen = as_bare if override else as_guessed
    mangled = chosen.mangled
    if chosen.param_pack_index_types is not None:
        for param, pack_type in zip(params, chosen.param_pack_index_types, strict=True):
            param.resolved_pack_index_type = pack_type
    access = access_level(el)
    is_deleted = el.get("deleted") == "1"
    # ADR-097: the export-dependent annotation is one shared rule over what
    # the header says (``extract/header_binding.py``). castxml omits the
    # mangled name of every destructor and of some overloaded constructors;
    # such a member cannot be looked up, and a user-declared public one is
    # public on header evidence: a user-declared (not ``artificial``), public,
    # non-deleted one, without contrary evidence. Before this fallback, a
    # removed or added constructor overload (case78, case111) and a virtual
    # destructor (castxml/clang parity gate, #582) read HIDDEN and vanished
    # from the public surface. Compiler-generated members stay hidden: they
    # have no declaration of their own to compare.
    unnamed_special = el.tag in ("Constructor", "Destructor") and not raw_mangled
    lookup = ExportLookup(
        candidates=(raw_mangled,) if raw_mangled else (),
        bare_name="" if labelled else name,
        linker_spelling=mangled,
        public_without_export=unnamed_special
        and access == AccessLevel.PUBLIC
        and not is_deleted
        and el.get("artificial") != "1",
        looked_up=not unnamed_special,
    )
    bound = bind_export(lookup, ctx.exports)
    ctx.last_export_lookup = lookup
    visibility_ = bound.visibility

    # Hoisted so the identity constructor is handed the identical values
    # the model object records, rather than a second, independently
    # recomputed opinion about the same facts (ADR-063 Phase 2).
    explicit_fact = function_explicit_fact(ctx, el, loc_el)
    return Function(
        name=name,
        mangled=mangled,
        return_type=ret_type,
        resolved_pack_index_return=chosen.resolved_pack_index_return,
        return_type_identities_fact=Fact.present(
            type_identities(ctx, ret_id) if ret_id else ()
        ),
        return_type_abi_fact=castxml_type_abi_fact(ctx, ret_id) if ret_id else None,
        return_by_value_fact=castxml_return_by_value_fact(ctx, ret_id),
        params=params,
        visibility=visibility_,
        **bound.surface_facts("castxml"),
        is_virtual=is_virtual,
        is_noexcept=bool(chosen.is_noexcept),
        is_noexcept_fact=(
            Fact.not_collected()
            if chosen.is_noexcept is None
            else Fact.present(chosen.is_noexcept)
        ),
        is_extern_c=chosen.is_extern_c,
        explicit_instantiation_fact=castxml_explicit_instantiation_fact(ctx, el),
        vtable_index=vtable_index,
        source_location=source_loc,
        is_static=el.get("static") == "1",
        member_kind_fact=castxml_member_kind(el.tag, el.get("static") == "1"),
        is_const=is_const,
        is_volatile=is_volatile,
        is_pure_virtual=el.get("pure_virtual") == "1",
        is_deleted=is_deleted,
        # castxml emits inline="1" only when the *first* declaration says
        # so; a later out-of-line `inline` definition is recovered from the
        # header text (see `out_of_line_inline`).
        constexpr_function_fact=ctx.clang_semantics.function_constexpr(
            el,
            ctx.target_triple,
            ctx.preprocessed,
            repr((decl_key, tuple(p.type for p in params))),
        ),
        is_inline=el.get("inline") == "1" or declared_inline_out_of_line(ctx, el),
        access=access,
        return_pointer_depth=ret_ptr_depth,
        ref_qualifier=chosen.ref_qualifier,
        is_explicit=explicit_fact.value if explicit_fact.is_present else None,
        is_explicit_fact=explicit_fact,
        # Hidden-friend marker: castxml records the link via the
        # ``befriending`` attribute on the class element. We resolved
        # the referenced ids upfront and check membership here.
        is_hidden_friend=el.get("id", "") in hidden_friend_owner_by_id,
        hidden_friend_owner=hidden_friend_owner_by_id.get(el.get("id", "")),
        # An owner is conceptually inapplicable for an ordinary (non-friend)
        # function -- not a missing-evidence gap -- so it gets its own
        # explicit Fact rather than falling through the generic bridge into
        # NOT_COLLECTED (Codex review, PR #982, same shape as is_explicit
        # above).
        hidden_friend_owner_fact=(
            Fact.present(hidden_friend_owner_by_id.get(el.get("id", "")))
            if el.get("id", "") in hidden_friend_owner_by_id
            else Fact.not_applicable()
        ),
        is_variadic=is_variadic,
        # Semantic contract / calling-convention attributes, filtered from
        # the compound ``attributes`` string (same channel as noexcept).
        contract_attributes=_contract_attributes_with_source_cc(ctx, el, name),
        exception_spec=function_exception_spec(ctx, el),
        # See _deprecation_marker for why this isn't a plain
        # el.get("deprecation") read.
        deprecated=_deprecation_marker(el),
        # Explicit C++11 `override` specifier: castxml has no dedicated
        # boolean for it (distinct from `overrides`, the id-reference
        # list used for vtable-slot dedup) — the `override` token is
        # embedded in the same compound `attributes` string as
        # `noexcept`/`final`. Only member-function forms that can
        # actually be virtual may carry it; a free function/operator or
        # a constructor never can, so those stay None (not merely
        # False) rather than asserting a fact that's not applicable.
        is_override=(
            bool(re.search(r"\boverride\b", el.get("attributes", "")))
            if el.tag in VIRTUAL_CAPABLE_TAGS
            else None
        ),
        # Same "confirmed non-gap, not missing evidence" shape as
        # is_explicit_fact above.
        is_override_fact=(
            Fact.present(bool(re.search(r"\boverride\b", el.get("attributes", ""))))
            if el.tag in VIRTUAL_CAPABLE_TAGS
            else Fact.not_applicable()
        ),
        # GetDeclAttributes appends final before the optional override token.
        # An annotation payload can contain a whitespace-delimited `final`.
        is_final=(
            el.get("attributes", "").removesuffix(" override").rsplit(" ", 1)[-1]
            == "final"
            if el.get("virtual") == "1"
            else None
        ),
        is_compiler_generated=el.get("artificial") == "1",
        entity_id=chosen.entity_id,
    )


def parse_functions(ctx: CastxmlParserContext) -> list[Function]:
    parsed: list[tuple[Element, Function]] = []
    hidden_friend_owner_by_id = build_hidden_friend_ids(ctx)
    for el in ctx.function_els:
        ctx.last_export_lookup = None
        ctx.last_spelling_choice = None
        func = parse_function_element(ctx, el, hidden_friend_owner_by_id)
        if func is not None:
            parsed.append((el, func))
            if ctx.last_export_lookup is not None:
                ctx.export_lookups[id(func)] = ctx.last_export_lookup
            if ctx.last_spelling_choice is not None:
                ctx.spelling_choices[id(func)] = ctx.last_spelling_choice
    separate_shared_static_keys([func for _, func in parsed])
    _record_dependencies(ctx, parsed)
    # System headers declare some entities twice under one key (glibc's cv
    # overloads, libstdc++'s copy ctor + same-signature converting template);
    # keep one record instead of handing the index a duplicate.
    return restore_deleted_declarations(
        ctx,
        collapse_benign_duplicates(
            parsed, lambda el: decl_is_system_dependency(ctx, el)
        ),
    )


def _record_dependencies(
    ctx: CastxmlParserContext, parsed: list[tuple[Element, Function]]
) -> None:
    """Record, for each function a re-spelling could group with another
    (ADR-097 step 3), whether it is a dependency declaration: ``bind()``
    repeats the benign-duplicate collapse under the chosen spellings."""

    def keys(func: Function) -> frozenset[str]:
        choice = ctx.spelling_choices.get(id(func))
        if choice is None:
            return frozenset({func.mangled})
        return frozenset(
            {func.mangled, choice.as_guessed.mangled, choice.as_bare.mangled}
        )

    for index in key_sharing_indexes([keys(func) for _, func in parsed]):
        el, func = parsed[index]
        ctx.function_dependencies[id(func)] = decl_is_system_dependency(ctx, el)
