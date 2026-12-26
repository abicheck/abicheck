"""Edit operators for the ``cxx_more`` seed: C++ classes, members and linkage.

Ground truth is declared from the Itanium C++ ABI and the language rules
(mangling, vtable and VTT layout, base-subobject placement, overload
resolution), never from abicheck's answer; see ``abiforge.operators`` for
the ``EditOp`` fields.

Evidence floors: a change in a mangled name is visible from the binary
alone; a layout or vtable shape needs DWARF; a specifier with no mangling or
layout effect (``explicit``, ``final``, ``override``, access, ``noexcept`` on
a member, a hidden friend, a scoped enum) needs headers.
"""

from __future__ import annotations

from typing import Any

from abiforge.model.exact import FindingAssertion, FindingScope
from abiforge.model.expect import Rule
from abiforge.model.opkit import (
    _OFFSET,
    _REMOVED,
    _SIZE,
    BUILD_RECORD,
    Edit,
    EditOp,
    Roles,
    _binary_mangled,
    _set,
)
from abiforge.model.producer_dwarf import records_deleted_member
from abiforge.model.seeds import CALLBACK_SEED, XCXX_SEED

__all__ = ["CXX_OPERATORS"]


def _op(name: str, roles: tuple[str, ...], edit: Edit, why: str, **kw: Any) -> EditOp:
    kw.setdefault("touches", roles)
    return EditOp(name, roles, edit, why, **kw)


def _replace(
    role: str, old: str, new: str, *, source: tuple[str, str] | None = None
) -> Edit:
    """Re-spell one fragment of *role*'s header (and optionally its source) text."""
    seed = CALLBACK_SEED if role in CALLBACK_SEED.roles else XCXX_SEED
    base_h, base_c = seed.roles[role]
    if old not in base_h:
        raise ValueError(f"{role}: {old!r} is not in its header text")
    header = base_h.replace(old, new, 1)
    src = None
    if source is not None:
        if source[0] not in base_c:
            raise ValueError(f"{role}: {source[0]!r} is not in its source text")
        src = base_c.replace(source[0], source[1], 1)

    def edit(r: Roles) -> dict[str, tuple[str, str]]:
        return _set(r, role, header, src)

    return edit


_COMPAT_ONLY: dict[str, Any] = {
    "verdict_min": "COMPATIBLE",
    "verdict_max": "COMPATIBLE",
}
_RISK: dict[str, Any] = {
    "verdict_min": "COMPATIBLE_WITH_RISK",
    "verdict_max": "COMPATIBLE_WITH_RISK",
}
_SOURCE_BREAK: dict[str, Any] = {"verdict_min": "API_BREAK", "verdict_max": "API_BREAK"}
_BINARY: dict[str, object] = {}
_HEADERS: dict[str, object] = {}

_SPECIFIERS = (
    _op(
        "ctor_explicit_removed",
        ("x.widget",),
        _replace("x.widget", "explicit Widget(int v);", "Widget(int v);"),
        "an implicit converting constructor: old binaries still bind, but "
        "rebuilt callers can now convert an int silently and resolve "
        "overloads differently, a behaviour risk",
        expected=frozenset({"CTOR_EXPLICIT_REMOVED"}),
        **_RISK,
        **_HEADERS,
        constructs=("special_member",),
        edit_classes=("special_member/explicit_removed",),
    ),
    _op(
        "ctor_explicit_added",
        ("x.gadget",),
        _replace("x.gadget", "Gadget(long g);", "explicit Gadget(long g);"),
        "copy-initialization from long (Gadget g = 6L) no longer compiles",
        expected=frozenset({"CTOR_EXPLICIT_ADDED"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        constructs=("special_member",),
        edit_classes=("special_member/explicit_added",),
    ),
    _op(
        "class_became_final",
        ("x.widget",),
        _replace("x.widget", "class Widget {", "class Widget final {"),
        "classes deriving from Widget no longer compile",
        expected=frozenset({"TYPE_BECAME_FINAL"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        edit_classes=("class/final_added",),
    ),
    _op(
        "class_lost_final",
        ("x.sealed",),
        _replace("x.sealed", "class Sealed final {", "class Sealed {"),
        "no symbol changes, but code built while Sealed was final may have "
        "devirtualized calls through a Sealed*; a new subclass's override "
        "is then never called from it, a risk",
        expected=frozenset({"TYPE_LOST_FINAL"}),
        **_RISK,
        **_HEADERS,
        edit_classes=("class/final_removed",),
    ),
    _op(
        "override_specifier_added",
        ("x.poly",),
        _replace(
            "x.poly",
            "struct Derived : Base { int m(); };",
            "struct Derived : Base { int m() override; };",
        ),
        "override only checks the declaration; the vtable is unchanged",
        expected=frozenset({"FUNC_OVERRIDE_SPECIFIER_ADDED"}),
        **_COMPAT_ONLY,
        **_HEADERS,
        edit_classes=("class_virtual/override_specifier_change",),
    ),
    _op(
        "member_noexcept_removed",
        ("x.calc",),
        _replace(
            "x.calc",
            "int safe() noexcept;",
            "int safe();",
            source=("int Calc::safe() noexcept", "int Calc::safe()"),
        ),
        "callers relying on the no-throw guarantee lose it; the mangled name is unchanged",
        expected=frozenset({"FUNC_NOEXCEPT_REMOVED"}),
        **_RISK,
        **_HEADERS,
        constructs=("method",),
        edit_classes=("method/noexcept_removed",),
    ),
    _op(
        "method_access_narrowed",
        ("x.calc",),
        _replace(
            "x.calc", "  int n(int a);\n", "protected:\n  int n(int a);\npublic:\n"
        ),
        "outside callers of Calc::n no longer compile; the symbol stays",
        expected=frozenset({"METHOD_ACCESS_CHANGED"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        constructs=("method",),
        edit_classes=("method/access_narrowed",),
    ),
    _op(
        "field_access_narrowed",
        ("x.calc",),
        _replace("x.calc", "  int field;\n", "private:\n  int field;\npublic:\n"),
        "outside users of Calc::field no longer compile; the layout is unchanged",
        expected=frozenset({"FIELD_ACCESS_CHANGED"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        edit_classes=("class/field_access_narrowed",),
    ),
    _op(
        "field_became_mutable",
        ("x.calc",),
        _replace("x.calc", "  int cache;\n", "  mutable int cache;\n"),
        "mutable relaxes const-correctness; the layout is unchanged",
        expected=frozenset({"FIELD_BECAME_MUTABLE"}),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        **_HEADERS,
        edit_classes=("class/field_mutable_change",),
    ),
    _op(
        "hidden_friend_added",
        ("x.cmp",),
        _replace(
            "x.cmp",
            "struct Cmp { int a; };",
            "struct Cmp { int a; friend bool operator<(Cmp x, Cmp y) { return x.a < y.a; } };",
        ),
        "a hidden friend found only by ADL adds an operation; nothing breaks",
        expected=frozenset({"HIDDEN_FRIEND_ADDED"}),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        **_HEADERS,
        edit_classes=("hidden_friend/friend_function_added",),
    ),
    _op(
        "hidden_friend_removed",
        ("x.cmp",),
        _replace(
            "x.cmp",
            "struct Eq { int a; friend bool operator==(Eq x, Eq y) { return x.a == y.a; } };",
            "struct Eq { int a; };",
        ),
        "e1 == e2 no longer compiles; the friend was inline, so no symbol leaves",
        expected=frozenset({"HIDDEN_FRIEND_REMOVED"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        edit_classes=("hidden_friend/friend_function_removed",),
    ),
    _op(
        "enum_became_scoped",
        ("x.tone",),
        _replace(
            "x.tone",
            "enum tone { T_LO, T_HI };",
            "enum class tone { T_LO, T_HI };",
            source=("t == T_LO", "t == tone::T_LO"),
        ),
        "unqualified T_LO and integer conversions no longer compile",
        expected=frozenset({"ENUM_BECAME_SCOPED"}),
        rules=(
            Rule(
                lambda c: (
                    c.flags.short_enums
                    and (c.sources or bool(BUILD_RECORD & c.evidence_set.atoms))
                ),
                {
                    "expected": frozenset(
                        {"ENUM_BECAME_SCOPED", "ENUM_UNDERLYING_SIZE_CHANGED"}
                    ),
                    "verdict_min": "BREAKING",
                    "verdict_max": None,
                },
                "-fshort-enums packs the unscoped enum into 1 byte; an enum class "
                "is int-sized whatever the flag, so sizeof(tone) 1 -> 4 also "
                "breaks every by-value use",
            ),
            Rule(
                lambda c: c.flags.short_enums,
                {"verdict_max": None},
                "-fshort-enums makes sizeof(tone) 1 -> 4, a real break, but the "
                "flag is unrecorded: the header shows the source break only",
            ),
        ),
        **_SOURCE_BREAK,
        **_HEADERS,
        edit_classes=("enum/scoped_change",),
    ),
    _op(
        "enum_lost_scoped",
        ("x.shade",),
        _replace(
            "x.shade",
            "enum class shade { dark, light };",
            "enum shade { dark, light };",
        ),
        "the enumerators leak into the enclosing scope and convert to int",
        expected=frozenset({"ENUM_LOST_SCOPED"}),
        verdict_min="COMPATIBLE_WITH_RISK",
        **_HEADERS,
        edit_classes=("enum_class/scoped_change",),
    ),
)

_MEMBERS = (
    _op(
        "callback_field_signature_changed",
        ("x.callbackfield",),
        _replace(
            "x.callbackfield",
            "CallbackSlot<void()> handler",
            "CallbackSlot<void(const Notice&)> handler",
        ),
        "a public callback slot changes its function signature; a consumer can "
        "no longer assign a pointer to the old callback type",
        expected=frozenset({"TYPE_FIELD_TYPE_CHANGED"}),
        rules=(
            Rule(
                lambda c: c.evidence == "headers" and c.header_backend == "clang",
                {
                    "assertions": (
                        FindingAssertion(
                            FindingScope(
                                frozenset({"STRUCT_FIELD_TYPE_CHANGED"}),
                                frozenset(
                                    {
                                        "callbacks::CallbackRecord::handler",
                                        "callbacks::CallbackRecord",
                                    }
                                ),
                            ),
                            (),
                        ),
                    )
                },
                "Clang and DWARF must report the qualified callback transition once",
            ),
        ),
        constructs=("struct",),
        edit_classes=("struct/retype_same_layout",),
    ),
    _op(
        "method_became_static",
        ("x.calc",),
        _replace("x.calc", "  int m(int a);\n", "  static int m(int a);\n"),
        "a static member takes no this: callers pass the object where a is expected",
        expected=frozenset({"FUNC_STATIC_CHANGED"}),
        constructs=("method",),
        edit_classes=("method/static_added",),
    ),
    _op(
        "method_ref_qualified",
        ("x.calc",),
        _replace(
            "x.calc",
            "  int r();\n",
            "  int r() &;\n",
            source=("int Calc::r()", "int Calc::r() &"),
        ),
        "a ref-qualifier is part of the mangled name: Calc::r() leaves the export table",
        expected=frozenset({"FUNC_REF_QUAL_CHANGED"}),
        rules=(_binary_mangled("FUNC_REF_QUAL_CHANGED"),),
        **_BINARY,
        constructs=("method",),
        edit_classes=("method/ref_qualifier_change",),
    ),
    _op(
        "method_deleted",
        ("x.calc",),
        _replace(
            "x.calc",
            "  int n(int a);\n",
            "  int n(int a) = delete;\n",
            source=("int Calc::n(int a) { return a + 2; }\n", ""),
        ),
        "a deleted member is no longer defined: callers fail to compile and to load",
        # castxml 0.7 drops a = delete'd member (known-gaps "frontend kind
        # parity", case38), so the header lane names the deletion a removal.
        any_of=(frozenset({"FUNC_DELETED", "FUNC_DELETED_DWARF"}) | _REMOVED,),
        rules=(
            Rule(
                lambda c: c.evidence == "headers" and c.header_backend != "castxml",
                {"expected": frozenset({"FUNC_DELETED"}), "any_of": ()},
                "the clang and gcc header backends record = delete",
            ),
            Rule(
                lambda c: (
                    c.evidence == "dwarf"
                    and records_deleted_member(c.producer) is False
                ),
                {"expected": frozenset({"FUNC_REMOVED"}), "any_of": ()},
                "this producer's DWARF omits DW_AT_deleted, so the deleted member "
                "is simply absent from DWARF and reads as a removal",
            ),
            Rule(
                lambda c: (
                    c.evidence == "dwarf" and records_deleted_member(c.producer) is True
                ),
                {"expected": frozenset({"FUNC_DELETED_DWARF"}), "any_of": ()},
                "DWARF records the deleted member (DW_AT_deleted)",
            ),
        ),
        **_BINARY,
        constructs=("method",),
        edit_classes=("method/deleted",),
    ),
    _op(
        "const_overload_removed",
        ("x.calc",),
        _replace(
            "x.calc",
            "  int g() const;\n",
            "",
            source=("int Calc::g() const { return 5; }", ""),
        ),
        "calls on a const Calc no longer compile and their symbol is gone",
        expected=frozenset({"REMOVED_CONST_OVERLOAD"}),
        any_of=(_REMOVED,),
        constructs=("method",),
        edit_classes=("method/overload_removed",),
    ),
    _op(
        "overload_added",
        ("x.over",),
        lambda r: _set(
            r,
            "x.over",
            "int pick(int a);\nint pick(double a);",
            "int pick(int a) { return a; }\nint pick(double a) { return (int)a + 100; }",
        ),
        "a new overload can capture calls that converted before",
        expected=frozenset({"OVERLOAD_ADDED"}),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        **_BINARY,
        edit_classes=("function/overload_added",),
    ),
    _op(
        "pure_virtual_added",
        ("x.poly",),
        _replace(
            "x.poly",
            "struct Base { virtual int m(); virtual ~Base(); };",
            "struct Base { virtual int m(); virtual int z() = 0; virtual ~Base(); };",
        ),
        "Base becomes abstract (new Base no longer compiles) and its vtable grows",
        # A *new* pure virtual: FUNC_PURE_VIRTUAL_ADDED names an existing
        # method becoming pure (method_became_pure_virtual).
        expected=frozenset({"TYPE_BECAME_ABSTRACT", "VTABLE_SLOT_COUNT_CHANGED"}),
        rules=(
            Rule(
                lambda c: c.objfmt == "pe" and c.evidence != "binary",
                {
                    "expected": frozenset(
                        {"TYPE_BECAME_ABSTRACT", "TYPE_VTABLE_CHANGED"}
                    )
                },
                "PE gets no _ZTV size from the Mach-O layout facts (WS-4 PR 1); "
                "the PE header pass that would carry them is WS-4 PR 2, so the "
                "vtable growth is named by the debug/header comparison until then",
            ),
            Rule(
                lambda c: c.evidence == "binary",
                {"expected": frozenset({"VTABLE_SLOT_COUNT_CHANGED"})},
                "symbols alone show the longer vtable, not that Base is abstract",
            ),
        ),
        **_BINARY,
        edit_classes=("class_virtual/pure_vfunc_added",),
    ),
)

_LINKAGE = (
    _op(
        "inline_namespace_bumped",
        ("x.ns",),
        lambda r: _set(
            r,
            "x.ns",
            XCXX_SEED.roles["x.ns"][0].replace(
                "inline namespace v1", "inline namespace v2"
            ),
            XCXX_SEED.roles["x.ns"][1].replace(
                "inline namespace v1", "inline namespace v2"
            ),
        ),
        "lib::v1::f1 becomes lib::v2::f1: every mangled name changes, the spelling does not",
        # The required kind is the name-structural fact at every evidence
        # level and toolchain. FUNC_LIKELY_RENAMED is a size-dependent
        # fingerprint guess (functions under the 8-byte floor are never
        # fingerprinted), so it is not required; a run that reports it is
        # not a failure.
        expected=frozenset({"INLINE_NAMESPACE_MOVED"}),
        **_BINARY,
        edit_classes=("inline_namespace/inline_namespace_bumped",),
    ),
    _op(
        "abi_tag_added",
        ("x.tagged",),
        lambda r: _set(
            r,
            "x.tagged",
            '__attribute__((abi_tag("v2"))) int tagf(int a);',
            '__attribute__((abi_tag("v2"))) int tagf(int a) { return a * 7; }',
        ),
        "an ABI tag is mangled into the name (tagf[abi:v2]): the old symbol is gone",
        expected=frozenset({"ABI_TAG_CHANGED"}),
        **_BINARY,
    ),
    _op(
        "base_became_virtual",
        ("x.vbase",),
        _replace("x.vbase", "struct VD : VB {", "struct VD : virtual VB {"),
        "a virtual base moves the VB subobject behind a vbase offset and adds a VTT",
        expected=frozenset({"BASE_CLASS_VIRTUAL_CHANGED"}),
        any_of=(
            frozenset({"RTTI_INHERITANCE_CHANGED"}),
            frozenset({"VTABLE_THUNK_SET_CHANGED"}),
        ),
        rules=(
            Rule(
                lambda c: c.objfmt != "elf",
                {"any_of": ()},
                "the RTTI-size and thunk-set kinds read the ELF symbol table "
                "(diff_elf_layout requires an ELF snapshot)",
            ),
        ),
        edit_classes=("inheritance/base_became_virtual",),
    ),
    _op(
        "bases_reordered",
        ("x.multi",),
        _replace("x.multi", "struct MI : B1, B2 {", "struct MI : B2, B1 {"),
        "swapping bases swaps their subobject offsets and the primary vtable",
        expected=frozenset({"BASE_CLASS_POSITION_CHANGED"}),
        any_of=(frozenset({"BASE_CLASS_OFFSET_CHANGED"}),),
        edit_classes=("inheritance/base_reorder",),
    ),
    _op(
        "primary_base_grew",
        ("x.multi",),
        _replace(
            "x.multi",
            "struct B1 { int a; virtual",
            "struct B1 { int a; long pad; virtual",
        ),
        "B2 moves inside MI: the this-adjusting thunk for MI::f2 gets a new offset",
        any_of=(
            frozenset({"VTABLE_THUNK_OFFSET_CHANGED"}),
            frozenset({"BASE_CLASS_OFFSET_CHANGED"}),
        ),
        rules=(
            Rule(
                lambda c: c.evidence == "binary",
                {"any_of": (frozenset({"VTABLE_THUNK_OFFSET_CHANGED"}),)},
                "symbols alone carry the thunk names, not the base offsets",
            ),
            Rule(
                lambda c: c.objfmt == "pe",
                {"any_of": ()},
                "PE (MinGW): thunk names are read from the ELF symbol table and "
                "the PE lane records no base-class offsets; this corpus's scope "
                "is ELF, so the layout break is owed only as BREAKING here",
            ),
        ),
        **_BINARY,
        edit_classes=("inheritance/base_layout_changed",),
    ),
    _op(
        "field_moved_to_new_polymorphic_base",
        ("x.config",),
        _replace(
            "x.config",
            "struct RecordConfig { unsigned inherited; unsigned local; };",
            "struct RecordBase { virtual ~RecordBase(); unsigned inherited; };\n"
            "struct RecordConfig : RecordBase { unsigned local; };",
            source=(
                "unsigned config_local_offset()",
                "RecordBase::~RecordBase() {}\nunsigned config_local_offset()",
            ),
        ),
        "public inherited remains source-accessible while the base vptr moves "
        "the client-visible local member",
        expected=frozenset({"TYPE_BASE_CHANGED", "VPTR_INTRODUCED"}),
        any_of=(_OFFSET, _SIZE),
        constructs=("class", "class_virtual", "inheritance"),
        edit_classes=(
            "inheritance/base_add_nonvirtual",
            "class_virtual/became_polymorphic",
            "class/standard_layout_lost",
        ),
    ),
    _op(
        "vptr_introduced",
        ("x.plain",),
        _replace(
            "x.plain",
            "struct Plain { int a; int get(); };",
            "struct Plain { int a; virtual int get(); };",
        ),
        "a first virtual adds a vptr at offset 0: a moves and the size grows; "
        "the existing get() itself became virtual",
        expected=frozenset({"VPTR_INTRODUCED", "FUNC_VIRTUAL_ADDED"}),
        constructs=(
            "class",
            "class_virtual",
        ),
        edit_classes=(
            "class_virtual/became_polymorphic",
            "class/standard_layout_lost",
        ),
    ),
    _op(
        "method_became_pure_virtual",
        ("x.plain",),
        _replace(
            "x.plain",
            "struct Plain { int a; int get(); };",
            "struct Plain { int a; virtual int get() = 0; };",
        ),
        "an existing method becomes pure virtual (its out-of-line definition "
        "stays): Plain is abstract, so consumers can no longer construct it, "
        "and the new vptr moves a and grows the size",
        expected=frozenset({"FUNC_PURE_VIRTUAL_ADDED"}),
        rules=(
            Rule(
                lambda c: c.evidence == "dwarf" and c.producer.family == "gcc",
                {"expected": frozenset({"FUNC_VIRTUAL_ADDED"})},
                "no evidence of the pure specifier exists here: GCC writes "
                "DW_VIRTUALITY_virtual for a pure virtual, and Plain has no key "
                "function, so its vtable (whose __cxa_pure_virtual slot would "
                "show it) is emitted nowhere -- only get() becoming virtual is "
                "observable",
            ),
        ),
        edit_classes=("class/became_abstract",),
    ),
)

_QUALIFIERS = (
    _op(
        "field_lost_mutable",
        ("x.quals",),
        _replace("x.quals", "  mutable int hits;\n", "  int hits;\n"),
        "code that writes q.hits through a const Quals no longer compiles; "
        "the layout is unchanged",
        expected=frozenset({"FIELD_LOST_MUTABLE"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        edit_classes=("class/field_mutable_change",),
    ),
    _op(
        "field_lost_const",
        ("x.quals",),
        _replace("x.quals", "  const int k;\n", "  int k;\n"),
        "dropping const on a member only permits more writes; size, offsets "
        "and mangled names are unchanged",
        expected=frozenset({"FIELD_LOST_CONST"}),
        **_COMPAT_ONLY,
        **_HEADERS,
        edit_classes=("class/field_cv_change",),
    ),
    _op(
        "field_lost_volatile",
        ("x.quals",),
        _replace("x.quals", "  volatile int reg;\n", "  int reg;\n"),
        "the layout is unchanged, but rebuilt code may cache or elide reads "
        "of reg that the library or hardware relies on, a risk",
        expected=frozenset({"FIELD_LOST_VOLATILE"}),
        **_RISK,
        **_HEADERS,
        edit_classes=("class/field_cv_change",),
    ),
    _op(
        "static_member_access_narrowed",
        ("x.quals",),
        _replace(
            "x.quals",
            "  static int count;\n",
            "private:\n  static int count;\npublic:\n",
        ),
        "outside uses of Quals::count no longer compile; its symbol stays exported",
        expected=frozenset({"VAR_ACCESS_CHANGED"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        constructs=("static_member",),
        edit_classes=("static_member/static_member_access_narrowed",),
    ),
    _op(
        "type_lost_abstract",
        ("x.shape",),
        _replace(
            "x.shape",
            "virtual int area() = 0;",
            "virtual int area();",
            source=(
                "Shape::~Shape() {}",
                "Shape::~Shape() {}\nint Shape::area() { return 0; }",
            ),
        ),
        "Shape becomes instantiable; the vtable keeps its shape (the pure "
        "slot now names Shape::area) and no existing use breaks",
        expected=frozenset({"TYPE_LOST_ABSTRACT"}),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        **_HEADERS,
        edit_classes=("class_virtual/vfunc_lost_pure",),
    ),
    _op(
        "override_specifier_removed",
        ("x.ovr",),
        _replace("x.ovr", "int h() override;", "int h();"),
        "the vtable is unchanged, but a later signature drift in OBase::h "
        "would silently stop ODer::h overriding it, a risk",
        expected=frozenset({"FUNC_OVERRIDE_SPECIFIER_REMOVED"}),
        **_RISK,
        **_HEADERS,
        edit_classes=("class_virtual/override_specifier_change",),
    ),
)

_DEFAULTS = (
    _op(
        "field_default_initializer_changed",
        ("x.defs",),
        _replace("x.defs", "int depth = 4;", "int depth = 8;"),
        "a default member initializer is inlined into the caller's own "
        "constructor code: old binaries keep 4, rebuilt ones get 8; layout "
        "and symbols are unchanged",
        expected=frozenset({"FIELD_DEFAULT_INITIALIZER_CHANGED"}),
        **_COMPAT_ONLY,
        **_HEADERS,
        edit_classes=("class/member_initializer_changed",),
    ),
    _op(
        "field_default_initializer_removed",
        ("x.defs",),
        _replace("x.defs", "int mode = 1;", "int mode;"),
        "rebuilt callers that relied on the initializer now read an "
        "indeterminate mode, a behaviour risk; the layout is unchanged",
        expected=frozenset({"FIELD_DEFAULT_INITIALIZER_REMOVED"}),
        **_RISK,
        **_HEADERS,
        edit_classes=("class/member_initializer_removed",),
    ),
    _op(
        "field_deprecated_removed",
        ("x.defs",),
        _replace("x.defs", "[[deprecated]] int legacy;", "int legacy;"),
        "dropping [[deprecated]] only silences a warning",
        expected=frozenset({"FIELD_DEPRECATED_REMOVED"}),
        **_COMPAT_ONLY,
        **_HEADERS,
        constructs=("deprecation",),
        edit_classes=("deprecation/deprecated_removed",),
    ),
    _op(
        "static_member_access_widened",
        ("x.defs",),
        _replace(
            "x.defs",
            "private:\n  static int total;\npublic:\n",
            "  static int total;\n",
        ),
        "making Cfg::total public only lets more code name it",
        expected=frozenset({"VAR_ACCESS_WIDENED"}),
        **_COMPAT_ONLY,
        **_HEADERS,
        constructs=("static_member",),
        edit_classes=("static_member/static_member_access_widened",),
    ),
    _op(
        "param_default_value_changed",
        ("x.defs",),
        _replace(
            "x.defs", "int tune(int a, int b = 3);", "int tune(int a, int b = 7);"
        ),
        "a default argument is filled in at the call site: old binaries keep "
        "passing 3, rebuilt callers pass 7; the symbol is unchanged",
        expected=frozenset({"PARAM_DEFAULT_VALUE_CHANGED"}),
        **_COMPAT_ONLY,
        **_HEADERS,
        constructs=("function",),
        edit_classes=("function/default_argument_changed",),
    ),
    _op(
        "param_default_value_removed",
        ("x.defs",),
        _replace(
            "x.defs", "int shrink(int a, int b = 5);", "int shrink(int a, int b);"
        ),
        "shrink(1) no longer compiles; old binaries already pass both arguments",
        expected=frozenset({"PARAM_DEFAULT_VALUE_REMOVED"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        constructs=("function",),
        edit_classes=("function/default_argument_changed",),
    ),
    _op(
        "param_restrict_removed",
        ("x.defs",),
        _replace(
            "x.defs",
            "int fill(int* __restrict__ p, int n);",
            "int fill(int* p, int n);",
            source=("int fill(int* __restrict__ p, int n)", "int fill(int* p, int n)"),
        ),
        "a top-level restrict on a parameter is not part of the function type "
        "or its mangled name; only the aliasing promise changes",
        expected=frozenset({"PARAM_RESTRICT_CHANGED"}),
        **_COMPAT_ONLY,
        **_HEADERS,
        constructs=("function",),
        edit_classes=("function/param_qualifier_change",),
    ),
    _op(
        "extern_c_linkage_removed",
        ("x.defs",),
        _replace(
            "x.defs",
            'extern "C" int cfun(int a);',
            "int cfun(int a);",
            source=('extern "C" int cfun(int a)', "int cfun(int a)"),
        ),
        "the export cfun becomes _Z4cfuni: every binary that linked the C name "
        "fails to load",
        expected=frozenset({"FUNC_LANGUAGE_LINKAGE_CHANGED"}),
        rules=(_binary_mangled("FUNC_LANGUAGE_LINKAGE_CHANGED"),),
        **_BINARY,
        constructs=("function",),
        edit_classes=("function/language_linkage_change",),
    ),
)

_SHAPES = (
    _op(
        "callback_overload_accepts_empty_initializer",
        ("cb.overload", "cb.gate"),
        _replace(
            "cb.overload",
            "int set_callback(std::function<int()>&& callback);",
            "int set_callback(std::function<int()>&& callback);\n"
            "int set_callback(std::function<int(int)>&& callback);",
            source=(
                "return callback ? callback() : 0; }",
                "return callback ? callback() : 0; }\n"
                "int set_callback(std::function<int(int)>&& callback) { return callback ? callback(7) : 0; }",
            ),
        ),
        "An empty initializer can construct either callback specialization. "
        "The frozen client and its typed lambda retain the original call.",
        expected=frozenset({"OVERLOAD_AMBIGUITY_INTRODUCED"}),
        touches=("cb.overload",),
        **_RISK,
        edit_classes=("function/overload_added",),
    ),
    _op(
        "constructor_defaulted_parameter_added",
        ("x.ctor2",),
        _replace(
            "x.ctor2",
            "CO(int a);",
            "CO(int a, int b = 0);",
            source=("CO::CO(int a) : v(a) {}", "CO::CO(int a, int b) : v(a + b) {}"),
        ),
        "the added argument is supplied at the call site on rebuild, but the "
        "old executable still imports the one-argument constructor",
        any_of=(_REMOVED,),
        constructs=("function",),
        edit_classes=("function/param_added",),
        witnesses=1,
    ),
    _op(
        "constructor_existing_parameter_defaulted",
        ("x.ctor2",),
        _replace("x.ctor2", "CO(int a);", "CO(int a = 0);"),
        "a default on an existing parameter preserves its linkage and the "
        "meaning of existing calls",
        expected=frozenset({"PARAM_DEFAULT_VALUE_ADDED"}),
        **_COMPAT_ONLY,
        constructs=("function",),
        edit_classes=("function/default_argument_changed",),
        witnesses=1,
    ),
    _op(
        "virtual_noexcept_added",
        ("x.vnx",),
        _replace(
            "x.vnx",
            "virtual int f();",
            "virtual int f() noexcept;",
            source=("int VN::f() {", "int VN::f() noexcept {"),
        ),
        "an overrider of VN::f declared without noexcept no longer compiles "
        "([except.spec]/8); the mangled name and the vtable are unchanged",
        expected=frozenset({"FUNC_VIRTUAL_NOEXCEPT_ADDED", "FUNC_NOEXCEPT_ADDED"}),
        **_SOURCE_BREAK,
        **_HEADERS,
        edit_classes=("class_virtual/vfunc_exception_spec_change",),
    ),
    _op(
        "converting_ctor_overload_added",
        ("x.ctor2",),
        _replace(
            "x.ctor2",
            "CO(int a);",
            "CO(int a);\n  CO(long a);",
            source=(
                "CO::CO(int a) : v(a) {}",
                "CO::CO(int a) : v(a) {}\nCO::CO(long a) : v((int)a) {}",
            ),
        ),
        "CO(int) still wins for an int, but CO(1.5) or CO(2u) becomes ambiguous "
        "between CO(int) and CO(long): some rebuilt callers stop compiling, no "
        "existing binary changes",
        expected=frozenset({"CTOR_OVERLOAD_AMBIGUITY_RISK"}),
        rules=(
            Rule(
                lambda c: c.evidence == "headers",
                {
                    "expected": frozenset(
                        {
                            "CTOR_OVERLOAD_AMBIGUITY_RISK",
                            "OVERLOAD_AMBIGUITY_INTRODUCED",
                        }
                    )
                },
                "the header lane also sees the overload set itself",
            ),
        ),
        **_RISK,
        constructs=("special_member",),
        edit_classes=("special_member/ctor_overload_added",),
    ),
    _op(
        "vtt_grew",
        ("x.vtt",),
        _replace(
            "x.vtt",
            "struct VB2 : virtual VA {",
            "struct VX : virtual VA { int x; virtual ~VX(); };\n"
            "struct VB2 : virtual VA, virtual VX {",
            source=("VA::~VA() {}", "VA::~VA() {}\nVX::~VX() {}"),
        ),
        "a second virtual base adds construction-vtable entries to VB2's VTT and "
        "moves VB2's subobjects: binaries built against the old layout break",
        expected=frozenset({"VTT_SLOT_COUNT_CHANGED"}),
        rules=(
            Rule(
                lambda c: c.objfmt != "elf",
                {"expected": frozenset()},
                "the VTT's slot count is read from the size of its _ZTT symbol in "
                "the ELF symbol table (diff_elf_layout); off ELF the layout break "
                "is owed only as BREAKING",
            ),
        ),
        **_BINARY,
        edit_classes=("inheritance/base_add_virtual",),
    ),
    _op(
        "field_added_in_tail_padding",
        ("x.tailpad",),
        _replace(
            "x.tailpad",
            "struct FC { int a; char b; };",
            "struct FC { int a; char b; char c; };",
        ),
        "c lands in FC's tail padding: size, alignment and every existing "
        "offset stay put, so old binaries see the same layout",
        expected=frozenset({"TYPE_FIELD_ADDED_COMPATIBLE"}),
        rules=(
            Rule(
                lambda c: (
                    c.evidence == "headers"
                    and c.stripped
                    and not c.build_data
                    and not c.sources
                    and c.flags.pack is None
                    and not c.flags.short_enums
                ),
                {
                    "expected": frozenset(
                        {
                            "TYPE_FIELD_ADDED_COMPATIBLE",
                            "LAYOUT_BUILD_CONFIG_UNVERIFIED",
                        }
                    ),
                    "verdict_min": "COMPATIBLE_WITH_RISK",
                    "verdict_max": "COMPATIBLE_WITH_RISK",
                },
                "a stripped binary cannot confirm that FC used the padding seen in the header",
            ),
            Rule(
                lambda c: c.flags.pack is not None,
                {
                    "expected": frozenset(),
                    "any_of": (
                        frozenset({"TYPE_SIZE_CHANGED"}),
                        frozenset({"TYPE_FIELD_ADDED_COMPATIBLE"}),
                    ),
                    "verdict_min": "BREAKING",
                    "verdict_max": None,
                },
                "-fpack-struct leaves no tail padding: c grows FC from 5 to 6 bytes",
            ),
        ),
        **_COMPAT_ONLY,
        edit_classes=("struct/insert_tail_absorbed",),
    ),
    _op(
        "field_inserted_in_padding",
        ("x.inspad",),
        _replace(
            "x.inspad",
            "struct IP { char a; int b; };",
            "struct IP { char a; char x; int b; };",
        ),
        "x lands in the hole between IP's a and b: b keeps offset 4 and sizeof "
        "stays 8, so every existing offset and size is unchanged",
        expected=frozenset({"TYPE_FIELD_ADDED_COMPATIBLE"}),
        rules=(
            Rule(
                # Only 1-byte packing removes the hole: at pack=2 or 4, b stays
                # at 2 or 4 on both sides and the insertion is still absorbed.
                lambda c: c.flags.pack == 1,
                {
                    "expected": frozenset(),
                    "any_of": (
                        _OFFSET,
                        _SIZE,
                        frozenset({"TYPE_FIELD_ADDED_COMPATIBLE"}),
                    ),
                    "verdict_min": "BREAKING",
                    "verdict_max": None,
                },
                "-fpack-struct=1 leaves no hole: x pushes b from offset 1 to 2 and "
                "sizeof from 5 to 6",
            ),
        ),
        **_COMPAT_ONLY,
        edit_classes=("struct/insert_middle_absorbed",),
    ),
    _op(
        "field_removed_without_shrink",
        ("x.rmpad",),
        _replace(
            "x.rmpad",
            "struct RP { char a; char x; int b; };",
            "struct RP { char a; int b; };",
        ),
        "x sat in RP's hole: removing it leaves b at offset 4 and sizeof at 8, so "
        "no offset or size changes, but the removed member is gone for every reader",
        any_of=(frozenset({"TYPE_FIELD_REMOVED"}),),
        rules=(
            Rule(
                lambda c: c.flags.pack == 1,  # wider packing keeps the hole
                {
                    "any_of": (
                        frozenset({"TYPE_FIELD_REMOVED"}),
                        _OFFSET,
                        _SIZE,
                    ),
                },
                "-fpack-struct=1 leaves no hole: removing x pulls b from offset 2 to 1 "
                "and sizeof from 6 to 5",
            ),
        ),
        touches=("x.rmpad",),
        edit_classes=("struct/remove_middle_absorbed",),
    ),
    _op(
        "default_argument_added",
        ("x.over",),
        _replace("x.over", "int pick(int a);", "int pick(int a = 3);"),
        "a parameter gains a default argument: the symbol, the signature and "
        "every existing call are unchanged (the default is substituted at the "
        "call site), so nothing breaks; the headers show the added default, "
        "which is reported as compatible API evolution",
        expected=frozenset({"PARAM_DEFAULT_VALUE_ADDED"}),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        edit_classes=("function/default_argument_changed",),
    ),
    _op(
        "func_became_extern_c",
        ("x.helper",),
        _replace(
            "x.helper",
            "int enp_a(int a);",
            'extern "C" int enp_a(int a);',
        ),
        'the declaration gains extern "C": the function is now exported as '
        "enp_a instead of its mangled name, so every existing binary's import "
        "of the mangled name is unresolved",
        expected=frozenset({"FUNC_LANGUAGE_LINKAGE_CHANGED"}),
        rules=(_binary_mangled("FUNC_LANGUAGE_LINKAGE_CHANGED"),),
        **_BINARY,
        edit_classes=("function/language_linkage_change",),
    ),
    _op(
        "source_only_export_added",
        ("x.helper",),
        _replace(
            "x.helper",
            "int enp_a(int a);",
            "int enp_a(int a);",
            source=(
                "int enp_a(int a) { return a; }",
                "int enp_a(int a) { return a; }\nint enp_hidden_helper(int a) { return a * 9; }",
            ),
        ),
        "a helper defined only in the source becomes a new export no header "
        "declares: nothing existing changes, but against the headers' public "
        "contract it is an accidental export consumers can start binding to "
        "(an ABI-hygiene risk, ADR-035)",
        expected=frozenset({"FUNC_ADDED_ELF_ONLY"}),
        rules=(
            Rule(
                lambda c: c.flags.visibility == "hidden",
                {
                    "expected": frozenset(),
                    "verdict_min": "NO_CHANGE",
                    "verdict_max": "NO_CHANGE",
                    "observable": False,
                },
                "under -fvisibility=hidden only declarations inside the header's "
                "visibility push(default) are exported; the source-only helper "
                "stays local, so the binary's export table does not change",
            ),
            Rule(
                lambda c: c.evidence in ("binary", "dwarf"),
                {"expected": frozenset({"FUNC_ADDED"}), "verdict_max": "COMPATIBLE"},
                "without a header to miss it from, the export is an ordinary addition",
            ),
            Rule(
                lambda c: c.objfmt != "elf",
                {"expected": frozenset({"FUNC_ADDED"})},
                "off ELF the undeclared-export kind (read from the ELF export table) "
                "is not owed, but the export a header set does not declare is the "
                "same hygiene risk on a Mach-O or PE export table",
            ),
        ),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        **_BINARY,
        edit_classes=("function/export_declaration_mismatch",),
    ),
)

CXX_OPERATORS: tuple[EditOp, ...] = (
    *_SPECIFIERS,
    *_MEMBERS,
    *_LINKAGE,
    *_QUALIFIERS,
    *_DEFAULTS,
    *_SHAPES,
)
