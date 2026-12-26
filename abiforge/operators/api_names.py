"""Edit operators for the ``cxx_names`` seed (``abiforge.model.api_names_seed``).

Ground truth comes from C++ name lookup, overload resolution, access control,
constant evaluation and template instantiation, and for the few binary edits
from the Itanium C++ ABI. The execution oracle checks each one: the client of
the edited fixture compiles against the old header and must (or must not)
compile against the new one.

Three template edits (an assertion, a deduction guide, a specialization)
break only a client whose own argument the changed expression answers
differently for. The library alone cannot say which, so their ground truth is
COMPATIBLE_WITH_RISK, and the pinned client uses an argument that survives. An
``explicit`` condition that makes more types explicit rejects a client of each
of them, and the pinned client is one.

Every edit is visible in the public header text, so the evidence floor is the
primary ``{B,H}`` configuration; nothing here needs debug info or sources.
"""

from __future__ import annotations

from typing import Any

from abiforge.model.api_names_seed import FIXTURES, GATE, guarded
from abiforge.model.config import Config, StdRange
from abiforge.model.opkit import EditOp, Roles, _set
from abiforge.model.seeds import RoleText

__all__ = ["API_NAME_OPERATORS"]

_SOURCE_BREAK: dict[str, Any] = {"verdict_min": "API_BREAK", "verdict_max": "API_BREAK"}
_BREAKING: dict[str, Any] = {"verdict_min": "BREAKING"}
_RISK: dict[str, Any] = {
    "verdict_min": "COMPATIBLE_WITH_RISK",
    "verdict_max": "COMPATIBLE_WITH_RISK",
}
_CLEAN: dict[str, Any] = {"verdict_min": "NO_CHANGE", "verdict_max": "COMPATIBLE"}

_SINCE = {
    201703: StdRange("c++", "c++17", "ISO/IEC 14882:2017"),
    202002: StdRange("c++", "c++20", "ISO/IEC 14882:2020"),
}


def _headers(config: Config) -> str | None:
    """These edits live in the public header text."""
    if config.evidence == "headers":
        return None
    return "a source-only name is recorded by the public headers alone"


#: What the experimental native GCC backend leaves out of its snapshot
#: (``docs/use/native-gcc.md``): the source-name table, friend templates,
#: static assertions, variable template patterns and deduction guides.
_NOT_IN_NATIVE_GCC = frozenset(
    {
        "class_template_friend_dropped",
        "class_template_method_const_lost",
        "constinit_lost_for_dynamic_initializer",
        "deduction_guide_retargeted",
        "deleted_overload_added",
        "explicit_condition_tightened",
        "function_template_dropped",
        "function_template_parameter_added",
        "function_template_return_dropped",
        "inheriting_constructor_dropped",
        "namespace_alias_dropped",
        "namespace_alias_retargeted",
        "namespace_using_dropped",
        "overload_hides_base_member",
        "pure_attribute_added",
        "static_assert_tightened",
        "using_declaration_dropped",
        "using_directive_dropped",
        "variable_template_specialized",
    }
)


def _headers_without_native_gcc(config: Config) -> str | None:
    if config.evidence == "headers" and config.header_backend == "gcc":
        return "the experimental native GCC backend does not record this name"
    return _headers(config)


def _op(
    name: str,
    fixture: str,
    header: str,
    kinds: str,
    why: str,
    *,
    source: str | None = None,
    **kw: Any,
) -> EditOp:
    role = f"nm.{fixture}"
    base = FIXTURES[fixture]

    def edit(r: Roles) -> dict[str, RoleText]:
        return _set(
            r,
            role,
            guarded(header, base.since),
            None if source is None else guarded(source, base.since),
        )

    if base.since in _SINCE:
        kw.setdefault("standards", (_SINCE[base.since],))
    kw.setdefault(
        "precondition",
        _headers_without_native_gcc if name in _NOT_IN_NATIVE_GCC else _headers,
    )
    kw.setdefault("constructs", (base.construct,))
    return EditOp(
        name,
        (role, GATE),
        edit,
        why,
        expected=frozenset(kinds.split()),
        touches=(role,),
        **kw,
    )


def _swap(fixture: str, old: str, new: str) -> str:
    text = FIXTURES[fixture].header
    if old not in text:
        raise ValueError(f"{fixture}: {old!r} is not in its header text")
    return text.replace(old, new, 1)


_TMPL = ("template/definition_changed",)
_TMPL_GONE = ("template/template_removed",)

_LOOKUP = (
    _op(
        "using_declaration_dropped",
        "using",
        _swap("using", "using NmUb::g; ", ""),
        "USING_DECLARATION_REMOVED",
        "NmUd::g(const char *) now hides NmUb::g(int): d.g(3) no longer compiles",
        **_SOURCE_BREAK,
        edit_classes=("using_declaration/using_removed",),
    ),
    _op(
        "inheriting_constructor_dropped",
        "inherit",
        _swap("inherit", " using NmIb::NmIb; ", ""),
        "USING_DECLARATION_REMOVED",
        "NmId has no constructor from int any more",
        **_SOURCE_BREAK,
        edit_classes=("using_declaration/inheriting_ctor_removed",),
    ),
    _op(
        "namespace_using_dropped",
        "nsusing",
        _swap("nsusing", " using nm_src::Tok; ", ""),
        "USING_DECLARATION_REMOVED",
        "nm_dst::Tok no longer names a type; the entity itself is unchanged",
        **_SOURCE_BREAK,
        edit_classes=("using_declaration/using_removed",),
    ),
    _op(
        "using_directive_dropped",
        "directive",
        _swap("directive", " using namespace nm_v1; ", ""),
        "USING_DECLARATION_REMOVED",
        "nm_api::nm_dir no longer finds nm_v1::nm_dir",
        **_SOURCE_BREAK,
        edit_classes=("using_declaration/using_directive_removed",),
    ),
    _op(
        "namespace_alias_dropped",
        "alias",
        _swap("alias", "\nnamespace nm_al = nm_impl;", ""),
        "NAMESPACE_ALIAS_CHANGED",
        "nm_al is no longer declared",
        **_SOURCE_BREAK,
        edit_classes=("using_declaration/namespace_alias_removed",),
    ),
    _op(
        "namespace_alias_retargeted",
        "alias",
        _swap("alias", "nm_al = nm_impl;", "nm_al = nm_other;"),
        "NAMESPACE_ALIAS_CHANGED",
        "nm_al::Al names nothing in the new target",
        **_SOURCE_BREAK,
        edit_classes=("using_declaration/namespace_alias_retargeted",),
    ),
    _op(
        "overload_hides_base_member",
        "hide",
        _swap("hide", "NmHb { int z; };", "NmHb { int z; int g(const char *s); };"),
        "BASE_MEMBER_HIDDEN",
        "a derived g(const char *) hides the inherited g(int)",
        source=FIXTURES["hide"].source
        + "\nint NmHd::g(const char *s) { return s != 0; }",
        **_SOURCE_BREAK,
        edit_classes=("class/base_member_hidden",),
    ),
    _op(
        "deleted_overload_added",
        "deleted",
        _swap("deleted", "g(double v);", "g(double v); int g(int v) = delete;"),
        "DELETED_OVERLOAD_ADDED",
        "g(3) now resolves to the deleted overload",
        **_SOURCE_BREAK,
        constructs=("method",),
        edit_classes=("method/overload_added",),
    ),
    _op(
        "destructor_declared_beside_implicit_copy",
        "moves",
        _swap("moves", "NmMv { NmMvPart part; }", "NmMv { ~NmMv() {} NmMvPart part; }"),
        "",
        "the implicit move constructor goes away and a move expression selects "
        "the implicit copy instead ([class.copy.ctor]/8): clients still build, "
        "and no exported symbol moves",
        **_CLEAN,
        constructs=("special_member",),
        edit_classes=("special_member/move_removed",),
    ),
    _op(
        "array_delete_takes_size",
        "cookie",
        _swap(
            "cookie",
            "operator delete[](void *p)",
            "operator delete[](void *p, decltype(sizeof(0)))",
        ),
        "ARRAY_COOKIE_CHANGED",
        "a sized member operator delete[] makes new NmCk[n] store the element "
        "count (Itanium C++ ABI 2.7): the library returns an address past the "
        "cookie, and an old client frees that address",
        **_BREAKING,
        constructs=("operator_function",),
        edit_classes=("operator_function/allocation_function_change",),
    ),
    _op(
        "destructor_became_throwing",
        "dtor",
        _swap("dtor", "~NmDt();", "~NmDt() noexcept(false);"),
        "FUNC_NOEXCEPT_REMOVED",
        "a destructor is non-throwing unless declared otherwise "
        "([except.spec]/8): a client's noexcept(dt.~NmDt()) flips and a class with "
        "an NmDt member loses its non-throwing destructor",
        source=FIXTURES["dtor"].source.replace(
            "NmDt::~NmDt()", "NmDt::~NmDt() noexcept(false)"
        ),
        **_RISK,
        constructs=("special_member",),
        edit_classes=("special_member/dtor_exception_spec_change",),
    ),
)

_ACCESS = (
    _op(
        "private_field_made_public",
        "faccess",
        _swap("faccess", "private: int kept", "public: int kept"),
        "FIELD_ACCESS_WIDENED",
        "a private field becomes nameable; layout and existing uses are unchanged",
        edit_classes=("struct/member_access_change",),
        **_CLEAN,
    ),
    _op(
        "private_method_made_public",
        "maccess",
        _swap("maccess", "private: int tune", "public: int tune"),
        "METHOD_ACCESS_WIDENED",
        "a private member function becomes callable; its symbol is unchanged",
        **_CLEAN,
        constructs=("method",),
        edit_classes=("method/access_widened",),
    ),
    _op(
        "field_pointee_became_const",
        "pointee",
        _swap("pointee", "int *data", "const int *data"),
        "FIELD_POINTEE_QUALIFIER_CHANGED",
        "writing through the field no longer compiles; the pointer's layout is unchanged",
        edit_classes=("struct/retype_same_layout",),
        **_SOURCE_BREAK,
    ),
    _op(
        "class_template_friend_dropped",
        "friendt",
        _swap("friendt", " template <class> friend struct NmReader;", ""),
        "CLASS_TEMPLATE_FRIEND_REMOVED",
        "a client's NmReader specialization loses access to NmFr::v",
        **_SOURCE_BREAK,
        edit_classes=("class/friend_class_removed",),
    ),
)

_CONSTANTS = (
    _op(
        "pure_attribute_added",
        "attribute",
        "__attribute__((pure)) int nm_attr(int v);",
        "FUNC_CONTRACT_ATTRIBUTE_ADDED",
        "a rebuilt client may merge or drop calls on the new promise",
        edit_classes=("function/attribute_change",),
        **_RISK,
    ),
    _op(
        "constexpr_dropped",
        "constexpr",
        _swap("constexpr", "inline constexpr int", "inline int"),
        "FUNC_CONSTEXPR_REMOVED",
        "nm_cube(3) is no longer a constant expression",
        **_SOURCE_BREAK,
        edit_classes=("inline_function/constexpr_removed",),
    ),
    _op(
        "scoped_enum_became_unsigned",
        "enumsign",
        _swap("enumsign", "NmSg : signed char", "NmSg : unsigned char"),
        "ENUM_UNDERLYING_SIGNEDNESS_CHANGED",
        "the size stays one byte and the mangled name is unchanged, but the "
        "library widens a negative argument as a positive one",
        edit_classes=("enum_class/underlying_type_change",),
        **_BREAKING,
    ),
    _op(
        "static_assert_tightened",
        "assert",
        _swap("assert", "> 2", "> 4"),
        "STATIC_ASSERT_CHANGED",
        "an argument of 3 or 4 bytes no longer satisfies the assertion",
        edit_classes=_TMPL,
        **_RISK,
    ),
    _op(
        "constinit_lost_for_dynamic_initializer",
        "constinit",
        _swap("constinit", "constinit ", ""),
        "TLS_CONSTANT_INITIALIZATION_LOST",
        "a client built against constinit reads nm_tls directly and never runs "
        "the thread's dynamic initializer: it sees 0",
        source="static int nm_seed() { return nm_anchor(3); }\n"
        "thread_local int nm_tls = nm_seed();",
        **_BREAKING,
    ),
)

_TEMPLATES = (
    _op(
        "function_template_dropped",
        "ftmpl",
        "",
        "INLINE_FUNCTION_REMOVED",
        "a template the library never instantiates is gone from the header",
        edit_classes=_TMPL_GONE,
        **_SOURCE_BREAK,
    ),
    _op(
        "function_template_parameter_added",
        "ftmpl",
        "template <class T> T nm_twice(T v, T w) { return v + w; }",
        "HEADER_ONLY_FUNCTION_PARAMS_CHANGED",
        "nm_twice(4) no longer matches",
        edit_classes=_TMPL,
        **_SOURCE_BREAK,
    ),
    _op(
        "function_template_return_dropped",
        "ftmpl",
        "template <class T> void nm_twice(T v) { (void)v; }",
        "FUNC_RETURN_CHANGED",
        "nm_twice(4) still matches, but r += nm_twice(4) has no value to add",
        edit_classes=_TMPL,
        **_SOURCE_BREAK,
    ),
    _op(
        "alias_template_dropped",
        "atmpl",
        "",
        "TYPEDEF_REMOVED",
        "NmPtr<int> no longer names a type",
        edit_classes=_TMPL_GONE,
        **_SOURCE_BREAK,
    ),
    _op(
        "class_template_method_const_lost",
        "ctmpl",
        _swap("ctmpl", "size() const", "size()"),
        "HEADER_ONLY_FUNCTION_PARAMS_CHANGED",
        "size() cannot be called on a const NmBox",
        edit_classes=_TMPL,
        **_SOURCE_BREAK,
    ),
    _op(
        "named_specialization_grew",
        "named",
        _swap("named", "{ T v; }", "{ long head; T v; }"),
        "",
        "the header only names NmHeld<int>, yet the client allocates it and the "
        "library reads v at its new offset",
        edit_classes=_TMPL,
        any_of=(frozenset({"TYPE_SIZE_CHANGED", "TYPE_FIELD_ADDED"}),),
        **_BREAKING,
    ),
    _op(
        "variable_template_specialized",
        "vtmpl",
        _swap(
            "vtmpl",
            "= 1;\n",
            "= 1;\ntemplate <class T> inline constexpr int nm_width<T *> = 2;\n",
        ),
        "VARIABLE_TEMPLATE_PATTERN_CHANGED",
        "nm_width<T *> now selects the partial specialization",
        edit_classes=("template/specialization_added",),
        **_RISK,
    ),
    _op(
        "deduction_guide_retargeted",
        "guide",
        _swap("guide", "-> NmGd<int>", "-> NmGd<long>"),
        "DEDUCTION_GUIDE_SET_CHANGED",
        "NmGd{1} now deduces NmGd<long>",
        edit_classes=_TMPL,
        **_RISK,
    ),
    _op(
        "concept_dropped",
        "concept",
        "",
        "CONCEPT_REMOVED",
        "NmSized is no longer declared",
        **_SOURCE_BREAK,
        edit_classes=("concept/concept_removed",),
    ),
    _op(
        "explicit_condition_tightened",
        "explicit",
        _swap("explicit", "> 4)", "> 2)"),
        "CTOR_EXPLICIT_CONDITION_CHANGED",
        "copy-initializing NmEx from a 3 or 4 byte value needs an explicit "
        "conversion now",
        **_SOURCE_BREAK,
        constructs=("special_member",),
        edit_classes=("special_member/explicit_added",),
    ),
    _op(
        "designators_reordered",
        "designated",
        _swap(
            "designated",
            "[[no_unique_address]] NmEa a; [[no_unique_address]] NmEb b;",
            "[[no_unique_address]] NmEb b; [[no_unique_address]] NmEa a;",
        ),
        "AGGREGATE_DESIGNATOR_ORDER_CHANGED",
        "designators must follow declaration order; both empty members stay at offset 0",
        **_SOURCE_BREAK,
    ),
)

API_NAME_OPERATORS: tuple[EditOp, ...] = (*_LOOKUP, *_ACCESS, *_CONSTANTS, *_TEMPLATES)
