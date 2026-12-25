"""Common C++ class, namespace and constant edits (see ``common_edits``)."""

from __future__ import annotations

from dataclasses import replace

from abiforge.model.common_edits import Form, Seed, Step, pair
from abiforge.model.common_more import included_fixtures, included_steps
from abiforge.model.common_records import included_accessors, record_steps
from abiforge.model.common_templates import template_steps

# --- one type under two spellings, in every slot -----------------------------

#: slot -> (declarations using ``{T}``, source, client).
_SLOTS: dict[str, tuple[str, str, str, str]] = {
    "reference_parameter": (
        "int $(const {T} &v);",
        "int $(const {T} &v) {{ return (int)v.b; }}",
        "$_o::L v; v.a = 1; v.b = 2; r = $(v);",
        "FUNC_PARAMS_CHANGED FUNC_REMOVED",
    ),
    "value_result": (
        "{T} $();",
        "{T} $() {{ {T} v; v.a = 1; v.b = 2; return v; }}",
        "r = (int)$().b;",
        "FUNC_RETURN_CHANGED",
    ),
    "pointer_result": (
        "const {T} *$();",
        "const {T} *$() {{ static {T} v; v.a = 1; v.b = 2; return &v; }}",
        "r = (int)$()->b;",
        "FUNC_RETURN_CHANGED",
    ),
    "field": (
        "struct $ {{ {T} v; }};\nconst $ *$_new();",
        "const $ *$_new() {{ static $ s; s.v.a = 1; s.v.b = 2; return &s; }}",
        "r = (int)$_new()->v.b;",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    "method_parameter": (
        "struct $ {{ int use(const {T} *p) const; int k; }};",
        "int $::use(const {T} *p) const {{ return (int)p->b; }}",
        "$_o::L v; v.a = 1; v.b = 2; $ s; r = s.use(&v);",
        "FUNC_PARAMS_CHANGED FUNC_REMOVED",
    ),
    "method_result": (
        "struct $ {{ const {T} *get() const; int k; }};",
        "const {T} *$::get() const {{ static {T} v; v.a = 1; v.b = 2; return &v; }}",
        "$ s; r = (int)s.get()->b;",
        "FUNC_RETURN_CHANGED",
    ),
    "template_argument": (
        "template <class T> struct $_box {{ T v; }};\nint $(const $_box<{T}> *p);",
        "int $(const $_box<{T}> *p) {{ return (int)p->v.b; }}",
        "$_box<$_o::L> b; b.v.a = 1; b.v.b = 2; r = $(&b);",
        "FUNC_PARAMS_CHANGED FUNC_REMOVED",
    ),
    "variable": (
        "extern {T} $;",
        "{T} $ = {{1, 2}};",
        "r = (int)$.b;",
        "VAR_TYPE_CHANGED",
    ),
}

#: Two records of one name in two namespaces, and the names an edit may use.
_SCOPES = (
    "namespace $_o { struct L { int a; int b; }; }\n"
    "namespace $_p { struct L { double a; double b; }; }\n"
)
#: how -> (spelling, declarations before use).
_SPELLINGS: dict[str, tuple[str, str]] = {
    "leading_colons": ("::$_o::L", ""),
    "alias": ("$_al", "using $_al = $_o::L;\n"),
    "alias_chain": ("$_a2", "typedef $_o::L $_a1;\ntypedef $_a1 $_a2;\n"),
    "class_scope_alias": ("$_k::value", "struct $_k { typedef $_o::L value; };\n"),
    "using_declaration": ("L", "using $_o::L;\n"),
}


def _slot(slot: str, spelled: str, before: str = "") -> Form:
    header, source, client, _ = _SLOTS[slot]
    if spelled == "L":  # a using-declaration needs a scope of its own
        opened = "namespace $_q {\n"
        return Form(
            _SCOPES
            + opened
            + before
            + f"typedef {spelled} here;\n}}\n"
            + header.format(T="$_q::L"),
            source.format(T="$_q::L"),
            client.format(),
        )
    return Form(
        _SCOPES + before + header.format(T=spelled),
        source.format(T=spelled),
        client.format(),
    )


def _spelling_steps() -> list[Step]:
    out = []
    for slot, (_, _, _, kinds) in _SLOTS.items():
        name = f"cxx_spell_{slot}"
        old = _slot(slot, "$_o::L")
        for how, (spelled, before) in _SPELLINGS.items():
            out.append(
                Step(
                    f"{name}_{how}",
                    "respelled_type",
                    old,
                    _slot(slot, spelled, before),
                    "none",
                    "the same type after name lookup: one mangled name, one layout",
                    sibling=f"{name}_other_scope",
                    constructs=("typedef",),
                    edit_classes=("typedef/respelled",),
                    fixture=name,
                    point={"slot": slot, "spelling": how},
                )
            )
        out.append(
            Step(
                f"{name}_other_scope",
                "same_leaf_other_type",
                old,
                _slot(slot, "$_p::L"),
                "binary",
                "the last component is the same and the type is another one"
                + (
                    "; a result, field or variable type is in no mangled name"
                    if slot
                    in ("value_result", "pointer_result", "field", "method_result")
                    else ""
                ),
                kinds=(
                    f"{kinds} TYPE_FIELD_TYPE_CHANGED FUNC_REMOVED_ELF_ONLY "
                    "SYMBOL_SIZE_CHANGED",
                ),
                sibling=f"{name}_alias",
                constructs=("typedef",),
                edit_classes=("typedef/retarget_size_change",),
                fixture=name,
                point={"slot": slot, "spelling": "other_scope"},
            )
        )
    return out


# --- members the compiler declares -------------------------------------------


def _holder(members: str, source: str = "", client: str = "") -> Form:
    return Form(
        f"struct $ {{ {members} int v; }};\nint $_get($ s);",
        f"int $_get($ s) {{ return s.v; }}\n{source}",
        client or "$ s; s.v = 3; $ t(s); t = s; r = $_get(t);",
    )


def _member_steps() -> list[Step]:
    out: list[Step] = []
    declared = _holder(
        "$() {} $(const $ &) = default; $ &operator=(const $ &) = default;"
    )
    out += [
        Step(
            "cxx_defaulted_copies_dropped",
            "rule_of_zero",
            declared,
            _holder("$() {}"),
            "none",
            "the compiler declares the same copy operations and adds moves",
            sibling="cxx_copies_deleted",
            constructs=("class",),
            fixture="cxx_copies",
        ),
        Step(
            "cxx_copies_deleted",
            "rule_of_zero",
            declared,
            Form(
                "struct $ { $() {} $(const $ &) = delete; $ &operator=(const $ &) = "
                "delete; int v; };\nint $_get(const $ &s);",
                "int $_get(const $ &s) { return s.v; }",
            ),
            "binary",
            "copying clients do not compile, and the by-value entry point is gone",
            kinds=(
                "FUNC_DELETED INLINE_FUNCTION_REMOVED FUNC_REMOVED FUNC_PARAMS_CHANGED",
            ),
            sibling="cxx_defaulted_copies_dropped",
            constructs=("class",),
            fixture="cxx_copies",
        ),
        Step(
            "cxx_empty_inline_destructor_dropped",
            "rule_of_zero",
            Form(
                "struct $ { ~$() {} int v; };\nint $_get(const $ &s);",
                "int $_get(const $ &s) { return s.v; }",
                "$ s; s.v = 3; r = $_get(s);",
            ),
            Form(
                "struct $ { int v; };\nint $_get(const $ &s);",
                "int $_get(const $ &s) { return s.v; }",
            ),
            "none",
            "the implicit destructor does the same, and no entry point passes the "
            "class by value",
            sibling="cxx_destructor_added_to_value_argument",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("class",),
        ),
    ]
    plain = _holder("")
    out += [
        Step(
            "cxx_destructor_added_to_value_argument",
            "triviality_and_passing",
            plain,
            _holder("~$() {}"),
            "binary",
            "a non-trivial destructor moves the argument from a register to memory "
            "(Itanium C++ ABI 3.1.1)",
            kinds=(
                "TRIVIALLY_COPYABLE_LOST VALUE_ABI_TRAIT_CHANGED "
                "CALLING_CONVENTION_CHANGED",
            ),
            sibling="cxx_copy_assignment_added_to_value_argument",
            edit_classes=("struct/record_triviality_change",),
            fixture="cxx_value_argument",
        ),
        Step(
            "cxx_copy_assignment_added_to_value_argument",
            "triviality_and_passing",
            plain,
            _holder("$ &operator=(const $ &o) { v = o.v; return *this; }"),
            "none",
            "passing depends on the copy and move constructors and the destructor "
            "only; std::is_trivially_copyable flips",
            sibling="cxx_destructor_added_to_value_argument",
            verdict=("NO_CHANGE", "API_BREAK"),
            edit_classes=("struct/record_triviality_change",),
            fixture="cxx_value_argument",
        ),
    ]
    based = Form(
        "struct $_b { int k; };\nstruct $ : $_b { int v; };\nint $_get($ s);",
        "int $_get($ s) { return s.v; }",
        "$ s; s.v = 3; r = $_get(s);",
    )
    out += [
        Step(
            "cxx_destructor_added_to_derived_value_argument",
            "triviality_and_passing",
            based,
            Form(based.header.replace("{ int v", "{ ~$() {} int v"), based.source),
            "binary",
            "a base does not make a class non-trivial; the destructor does",
            kinds=(
                "TRIVIALLY_COPYABLE_LOST VALUE_ABI_TRAIT_CHANGED "
                "CALLING_CONVENTION_CHANGED",
            ),
            sibling="cxx_base_member_respelled",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_derived_value_argument",
        ),
        Step(
            "cxx_copies_deleted_on_derived_value_argument",
            "triviality_and_passing",
            based,
            Form(
                based.header.replace(
                    "{ int v",
                    "{ $() = default; $($ &&) = default; $(const $ &) = delete; int v",
                ),
                based.source,
            ),
            "source",
            "a deleted copy beside a trivial move still passes in registers; only "
            "copying clients fail",
            kinds=("FUNC_DELETED INLINE_FUNCTION_REMOVED",),
            sibling="cxx_base_member_respelled",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_derived_value_argument",
        ),
        Step(
            "cxx_base_member_respelled",
            "triviality_and_passing",
            based,
            Form(based.header.replace("int k", "signed int k"), based.source),
            "none",
            "`signed int` is `int`",
            sibling="cxx_copies_deleted_on_derived_value_argument",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_derived_value_argument",
        ),
    ]
    aggregate = Form(
        "struct $ { int w; int h; };\nint $_get(const $ *s);",
        "int $_get(const $ *s) { return s->h; }",
        "$ s = {1, 2}; r = $_get(&s);",
    )
    for name, members, breaks, why, sibling in (
        (
            "constructor_added",
            "$() : w(0), h(0) {}",
            "source",
            "a user-provided constructor: `$ s = {1, 2}` no longer compiles",
            "method_added",
        ),
        (
            "private_member_added",
            "private: friend int $_peek(const $ *); public:",
            "none",
            "a friend and access labels without private data leave an aggregate",
            "constructor_added",
        ),
        (
            "method_added",
            "int area() const { return w * h; }",
            "none",
            "a member function leaves an aggregate",
            "constructor_added",
        ),
    ):
        out.append(
            Step(
                f"cxx_aggregate_{name}",
                "aggregate_status",
                aggregate,
                Form(
                    aggregate.header.replace("{ int w", f"{{ {members} int w"),
                    aggregate.source
                    + (
                        "\nint $_peek(const $ *s) { return s->w; }"
                        * ("$_peek" in members)
                    ),
                ),
                breaks,
                why.replace("$", "S"),
                kinds=("AGGREGATE_INITIALIZATION_LOST",) if breaks != "none" else (),
                sibling=f"cxx_aggregate_{sibling}",
                constructs=("class",),
                fixture="cxx_aggregate",
            )
        )
    first_use = Form(
        "struct $ { int x; int y; };\nint $_get(const $ *s);",
        "int $_get(const $ *s) { return s->y; }",
        "$ s; s.x = 1; s.y = 2; r = $_get(&s);",
    )
    out += [
        Step(
            f"cxx_first_use_of_{name}",
            "first_use_of_implicit_member",
            first_use,
            Form(first_use.header + "\n" + use, first_use.source),
            "none",
            "the class text is unchanged; a header use makes the compiler define "
            "what it already declared",
            sibling="cxx_default_constructor_deleted",
            constructs=("class",),
            fixture="cxx_first_use",
            point={"use": name},
        )
        for name, use in (
            (
                "default_constructor",
                "inline $ $_origin() { $ p; p.x = 0; p.y = 0; return p; }",
            ),
            ("copy_assignment", "inline void $_set($ &a, const $ &b) { a = b; }"),
            ("base_constructor", "struct $_d : $ { $_d() : z(0) {} int z; };"),
        )
    ]
    out.append(
        Step(
            "cxx_default_constructor_deleted",
            "first_use_of_implicit_member",
            first_use,
            Form(
                first_use.header.replace("{ int x", "{ $() = delete; int x"),
                first_use.source,
            ),
            "source",
            "`$ s;` no longer compiles".replace("$", "S"),
            kinds=(
                "INLINE_FUNCTION_REMOVED FUNC_DELETED AGGREGATE_INITIALIZATION_LOST "
                "DELETED_OVERLOAD_ADDED",
            ),
            sibling="cxx_first_use_of_default_constructor",
            constructs=("class",),
            fixture="cxx_first_use",
        )
    )
    return out


# --- bases and virtual functions ---------------------------------------------


def _bases(before: str, bases: str, members: str = "$() {} int v;") -> Form:
    head = f"struct $ : {bases}" if bases else "struct $"
    return Form(
        f"{before}{head} {{ {members} }};\nint $_get(const $ *s);\nunsigned long $_size();",
        "int $_get(const $ *s) { return s->v; }\n"
        "unsigned long $_size() { return sizeof($); }",
        "$ s; s.v = 3; r = $_get(&s) * 2 + ($_size() == sizeof(s));",
    )


def _base_steps() -> list[Step]:
    e = "struct $_e1 {};\nstruct $_e2 {};\nstruct $_d1 { int k; };\nstruct $_x { int x; };\n"
    none, one = _bases(e, ""), _bases(e, "$_e1")
    listed = replace(
        _bases(e, "", "int v;"),
        client="$ s = {3}; r = $_get(&s) * 2 + ($_size() == sizeof(s));",
    )
    out = [
        Step(
            "cxx_empty_base_added_to_aggregate",
            "base_list_same_layout",
            listed,
            replace(_bases(e, "$_e1", "int v;"), client=""),
            "source",
            "the base takes the first place in the initializer list: `S s = {3};` "
            "no longer compiles",
            kinds=("TYPE_BASE_CHANGED",),
            sibling="cxx_empty_base_added",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_add_nonvirtual",),
            fixture="cxx_aggregate_no_base",
        ),
        Step(
            "cxx_empty_base_added",
            "base_list_same_layout",
            none,
            one,
            "none",
            "the empty base optimization gives the base no bytes: size and offsets stay",
            sibling="cxx_data_base_added",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("inheritance",),
            edit_classes=("inheritance/base_add_nonvirtual",),
            fixture="cxx_no_base",
        ),
        Step(
            "cxx_mixin_base_added",
            "base_list_same_layout",
            none,
            _bases(
                e
                + "template <class T> struct $_mix { int twice() const; };\nstruct $;\n",
                "$_mix<$>",
            ),
            "none",
            "a CRTP mixin without data is an empty base",
            sibling="cxx_data_base_added",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("inheritance",),
            edit_classes=("inheritance/base_add_nonvirtual",),
            fixture="cxx_no_base",
        ),
        Step(
            "cxx_data_base_added",
            "base_list_same_layout",
            none,
            _bases(e, "$_d1"),
            "binary",
            "the base's member moves every own member",
            kinds=("TYPE_BASE_CHANGED TYPE_SIZE_CHANGED TYPE_FIELD_OFFSET_CHANGED",),
            sibling="cxx_empty_base_added",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_add_nonvirtual",),
            fixture="cxx_no_base",
        ),
        Step(
            "cxx_empty_bases_reordered",
            "base_list_same_layout",
            _bases(e, "$_e1, $_e2"),
            _bases(e, "$_e2, $_e1"),
            "none",
            "two empty bases of different types both sit at offset 0",
            sibling="cxx_data_bases_reordered",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("inheritance",),
            edit_classes=("inheritance/base_reorder",),
        ),
        Step(
            "cxx_data_bases_reordered",
            "base_list_same_layout",
            Form(
                _bases(e, "$_d1, $_x").header,
                _bases(e, "$_d1, $_x").source,
                "$ s; s.k = 1; s.x = 2; s.v = 3; r = $_get(&s) * 2 + s.k; $_x *p = &s; "
                "r = r * 2 + $_x_of(p);",
            ),
            _bases(e, "$_x, $_d1"),
            "binary",
            "both base subobjects move",
            kinds=("BASE_CLASS_POSITION_CHANGED BASE_CLASS_OFFSET_CHANGED",),
            sibling="cxx_empty_bases_reordered",
            silent="the client reads the bases it wrote itself",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_reorder",),
        ),
    ]
    # The reordering client hands a base pointer to the library.
    fixed = out[-1]
    extra_h = "\nint $_x_of(const $ *s);"
    extra_s = "\nint $_x_of(const $ *s) { return s->x; }"
    out[-1] = Step(
        **{
            **{f: getattr(fixed, f) for f in fixed.__dataclass_fields__},
            "old": Form(
                fixed.old.header + extra_h,
                fixed.old.source + extra_s,
                "$ s; s.k = 1; s.x = 2; s.v = 3; r = $_x_of(&s);",
            ),
            "new": Form(fixed.new.header + extra_h, fixed.new.source + extra_s),
            "silent": "",
        }
    )
    exc = "struct $_root { virtual ~$_root(); int code; };\n"
    exc_src = "$_root::~$_root() {}\n"

    def leaf(middle: str, base: str) -> Form:
        return Form(
            f"{exc}{middle}struct $ : {base} {{ ~$(); }};\nvoid $_throw();",
            f"{exc_src}{'$_mid::~$_mid() {}' if middle else ''}\n$::~$() {{}}\n"
            "void $_throw() { $ e; e.code = 4; throw e; }",
            "try { $_throw(); } catch (const $_root &e) { r = e.code; }",
        )

    out += [
        Step(
            "cxx_intermediate_base_inserted",
            "base_list_same_layout",
            leaf("", "$_root"),
            leaf("struct $_mid : $_root { ~$_mid(); };\n", "$_mid"),
            "none",
            "the new base adds no data and no slot; the old base stays at offset 0 "
            "and stays reachable",
            sibling="cxx_intermediate_base_with_data_inserted",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("inheritance",),
            edit_classes=("inheritance/base_add_nonvirtual",),
            fixture="cxx_exception_leaf",
        ),
        Step(
            "cxx_intermediate_base_with_data_inserted",
            "base_list_same_layout",
            leaf("", "$_root"),
            leaf("struct $_mid : $_root { ~$_mid(); int why; long more; };\n", "$_mid"),
            "binary",
            "the class grows: an old client that creates one allocates too little",
            kinds=("TYPE_SIZE_CHANGED TYPE_BASE_CHANGED",),
            sibling="cxx_intermediate_base_inserted",
            silent="the client catches the exception and creates none",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_add_nonvirtual",),
            fixture="cxx_exception_leaf",
        ),
    ]
    widened = Form(
        "struct $_b { virtual ~$_b(); int k; };\nstruct $ : private $_b { $(); int v; };",
        "$_b::~$_b() {}\n$::$() : v(3) { k = 1; }",
        "$ s; r = s.v;",
    )
    out += pair(
        Step(
            "cxx_base_became_public",
            "base_access_widened",
            widened,
            Form(
                widened.header.replace(": private $_b", ": public $_b"),
                widened.source,
                "$ s; $_b *b = &s; r = b->k;",
            ),
            "none",
            "more conversions compile; layout and vtable stay",
            sibling="cxx_base_became_private",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("inheritance",),
            edit_classes=("inheritance/base_access_changed",),
        ),
        "cxx_base_became_private",
        breaks="source",
        why="the conversion to the base no longer compiles",
        kinds=("BASE_CLASS_ACCESS_NARROWED",),
        verdict=("API_BREAK", "BREAKING"),
    )
    pulled = Form(
        "struct $_b { int k; };\nstruct $ : $_b { int twice() const { return 2 * k; } };",
        "",
        "$ s; s.k = 2; int (*f)(const $ &) = 0; (void)f; r = s.twice();",
    )
    out += [
        Step(
            "cxx_inline_method_moved_to_base",
            "inline_method_moved",
            pulled,
            Form(
                "struct $_b { int k; int twice() const { return 2 * k; } };\nstruct $ : $_b { };"
            ),
            "none",
            "member lookup finds the base's function; nothing was exported",
            sibling="cxx_inline_method_moved_to_unrelated",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_inline_method",
        ),
        Step(
            "cxx_inline_method_moved_to_unrelated",
            "inline_method_moved",
            pulled,
            Form(
                "struct $_b { int k; };\nstruct $ : $_b { };\n"
                "struct $_u { int k; int twice() const { return 2 * k; } };"
            ),
            "source",
            "the class no longer has the member",
            kinds=("INLINE_FUNCTION_REMOVED FUNC_REMOVED",),
            sibling="cxx_inline_method_moved_to_base",
            constructs=("inheritance",),
            edit_classes=("inheritance/base_layout_changed",),
            fixture="cxx_inline_method",
        ),
    ]
    return out


def _virtual_steps() -> list[Step]:
    out: list[Step] = []

    def iface(override: str) -> Form:
        return Form(
            "struct $_p { virtual int first() { return 1; } };\n"
            "struct $_s { virtual int second() { return 2; } };\n"
            f"struct $ : $_p, $_s {{ {override} virtual int third() {{ return 3; }} }};\n"
            "int $_call($ *m);",
            "int $_call($ *m) { return m->third(); }",
            "$ m; r = $_call(&m);",
        )

    plain, overriding = iface(""), iface("virtual int second() { return 5; }")
    kinds = (
        "TYPE_VTABLE_CHANGED VTABLE_SLOT_COUNT_CHANGED FUNC_VIRTUAL_ADDED "
        "FUNC_VIRTUAL_REMOVED VIRTUAL_METHOD_ADDED",
    )
    out += pair(
        Step(
            "cxx_secondary_base_override_added",
            "override_of_secondary_base",
            plain,
            overriding,
            "binary",
            "an override of a non-primary base's function takes a slot of its own in "
            "the derived vtable (Itanium C++ ABI 2.5.2): the slot after it moves",
            kinds=kinds,
            sibling="cxx_primary_base_override_added",
            constructs=("class_virtual",),
            edit_classes=("class_virtual/override_added",),
            fixture="cxx_secondary_base",
        ),
        "cxx_secondary_base_override_removed",
        breaks="binary",
        why="the override's slot goes and the next one moves up",
        kinds=kinds,
        sibling="cxx_primary_base_override_added",
        edit_classes=("class_virtual/override_removed",),
    )
    out.append(
        Step(
            "cxx_primary_base_override_added",
            "override_of_secondary_base",
            plain,
            iface("virtual int first() { return 5; }"),
            "none",
            "an override of the primary base's function reuses its slot",
            sibling="cxx_secondary_base_override_added",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("class_virtual",),
            edit_classes=("class_virtual/override_added",),
            fixture="cxx_secondary_base",
        )
    )

    # A client that copies an object names the vtable just as one that creates
    # an object does, so the harmless case ends the copy too.
    sealed_copy = "$(); $(const $ &) = delete; "

    def closed(final: str, members: str, built: str = sealed_copy) -> Form:
        extra = "\nint $::extra() { return 7; }" if "extra" in members else ""
        extra += "\n$::$() : v(0) {}" if built else ""
        return Form(
            f"struct ${final} {{ {built}{members} int v; }};\n$ *$_new();",
            f"int $::first() {{ return 1; }}\nint $::second() {{ return 2; }}{extra}\n"
            "$ *$_new() { return new $(); }",
            "$ *p = $_new(); r = p->first() * 10 + p->second(); delete p;",
        )

    base = "virtual int first(); virtual int second();"
    sealed = closed(" final", base)
    out += [
        Step(
            "cxx_virtual_appended_to_final",
            "virtual_added_to_final_class",
            sealed,
            closed(" final", base + " virtual int extra();"),
            "none",
            "nobody can derive from the class, only library code names its vtable, "
            "and no old slot moves",
            sibling="cxx_virtual_inserted_in_final",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("class_virtual",),
            edit_classes=("class_virtual/vfunc_appended",),
            fixture="cxx_final_class",
        ),
        Step(
            "cxx_virtual_appended_to_final_with_implicit_constructor",
            "virtual_added_to_final_class",
            closed(" final", base, ""),
            closed(" final", base + " virtual int extra();", ""),
            "binary",
            "a program that creates an object names the vtable, and GCC then copies "
            "the shorter table into the program, which the library uses as well",
            kinds=("TYPE_VTABLE_CHANGED VTABLE_SLOT_COUNT_CHANGED",),
            sibling="cxx_virtual_appended_to_final",
            silent="the client lets the library create the object",
            constructs=("class_virtual",),
            edit_classes=("class_virtual/vfunc_appended",),
            fixture="cxx_final_class_implicit",
        ),
        Step(
            "cxx_virtual_appended_to_copyable_final",
            "virtual_added_to_final_class",
            closed(" final", base, "$(); "),
            closed(" final", base + " virtual int extra();", "$(); "),
            "binary",
            "a program that copies an object names the vtable, and GCC then copies "
            "the shorter table into the program, which the library uses as well",
            kinds=("TYPE_VTABLE_CHANGED VTABLE_SLOT_COUNT_CHANGED",),
            sibling="cxx_virtual_appended_to_final",
            silent="the client makes no copy",
            constructs=("class_virtual",),
            edit_classes=("class_virtual/vfunc_appended",),
            fixture="cxx_final_class_copyable",
        ),
        Step(
            "cxx_virtual_inserted_in_final",
            "virtual_added_to_final_class",
            sealed,
            closed(" final", "virtual int extra(); " + base),
            "binary",
            "every old slot moves",
            kinds=(
                "TYPE_VTABLE_CHANGED VTABLE_SLOT_COUNT_CHANGED FUNC_VIRTUAL_ADDED "
                "VIRTUAL_METHOD_ADDED",
            ),
            sibling="cxx_virtual_appended_to_final",
            silent="GCC and Clang call a final class's functions directly; the ABI "
            "lets a client go through the slot",
            constructs=("class_virtual",),
            edit_classes=("class_virtual/vfunc_inserted",),
            fixture="cxx_final_class",
        ),
    ]

    def result(decl: str, value: str) -> Form:
        return Form(
            f"struct $_b {{ {decl} }};\nstruct $ : $_b {{ {value} f() const; int v; }};\n"
            "$_b *$_new();",
            f"{value} $::f() const {{ return 4; }}\n$_b *$_new() {{ return new $(); }}",
            "r = (int)$_new()->f();",
        )

    leading = result("virtual int f() const = 0;", "int")
    out += [
        Step(
            "cxx_virtual_trailing_return",
            "virtual_result_respelled",
            leading,
            result("virtual auto f() const -> int = 0;", "int"),
            "none",
            "the same function type, mangled name and slot",
            sibling="cxx_pure_virtual_result_retyped",
            constructs=("class_virtual",),
            edit_classes=("class_virtual/override_specifier_change",),
            fixture="cxx_virtual_result",
        ),
        Step(
            "cxx_pure_virtual_result_retyped",
            "virtual_result_respelled",
            leading,
            result("virtual double f() const = 0;", "double"),
            "binary",
            "the slot returns in another register; a pure virtual has no symbol to show it",
            kinds=("FUNC_RETURN_CHANGED",),
            sibling="cxx_virtual_trailing_return",
            constructs=("class_virtual",),
            edit_classes=("class_virtual/vfunc_signature_changed",),
            fixture="cxx_virtual_result",
        ),
    ]
    return out


# --- access of nested types, and what private members may change --------------


def _access_steps() -> list[Step]:
    out: list[Step] = []
    for kind, decl, use in (
        ("struct", "struct In { int a; };", "$_c::In v; v.a = 3; r = v.a;"),
        ("enum", "enum class In { A = 3 };", "r = (int)$_c::In::A;"),
        ("typedef", "typedef int In;", "$_c::In v = 3; r = v;"),
    ):

        def form(access: str, client: str = "") -> Form:
            return Form(
                f"class $_c {{ {access}: {decl} public: $_c(); int k; }};",
                "$_c::$_c() : k(1) {}",
                client,
            )

        public = form("public", use)
        hidden = form("private", "$_c c; r = c.k;")
        out += pair(
            Step(
                f"cxx_nested_{kind}_became_private",
                "nested_type_access",
                public,
                hidden,
                "source",
                "a client that names the nested type is rejected",
                kinds=("TYPE_ACCESS_CHANGED",),
                sibling=f"cxx_nested_{kind}_became_public",
                constructs=("class",),
                point={"nested": kind},
            ),
            f"cxx_nested_{kind}_became_public",
            breaks="none",
            why="a private nested type becomes nameable",
            kinds=("TYPE_ACCESS_WIDENED",),
        )
        out.append(
            Step(
                f"cxx_nested_{kind}_became_protected",
                "nested_type_access",
                public,
                form("protected"),
                "source",
                "only derived classes can name the nested type",
                kinds=("TYPE_ACCESS_CHANGED",),
                sibling=f"cxx_nested_{kind}_became_public",
                constructs=("class",),
                fixture=f"cxx_nested_{kind}_became_private",
                point={"nested": kind},
            )
        )
    # The same edit under both labels: public is a break, private is nothing.
    members = {
        "inline_method_retyped": (
            "int f() { return 1; }",
            "long f() { return 1; }",
            "source",
        ),
        "inline_method_const": (
            "int f() { return 1; }",
            "int f() const { return 1; }",
            "none",
        ),
        "nested_enum_renumbered": (
            "enum In { A = 1, B = 2 };",
            "enum In { A = 2, B = 1 };",
            "source",
        ),
        "static_constant_retyped": (
            "static constexpr int k = 1;",
            "static constexpr long k = 1;",
            "source",
        ),
        "constructor_explicit": ("$(int);", "explicit $(int);", "source"),
    }
    use = {
        "inline_method_retyped": "int ($::*f)() = &$::f; (void)f; r = 1;",
        "inline_method_const": "$ s; r = s.f();",
        "nested_enum_renumbered": "r = $::A;",
        "static_constant_retyped": "r = (int)sizeof($::k);",
        "constructor_explicit": "$ s = 3; r = s.v;",
    }
    kinds = {
        "inline_method_retyped": "FUNC_RETURN_CHANGED",
        "nested_enum_renumbered": "ENUM_MEMBER_VALUE_CHANGED ENUM_LAST_MEMBER_VALUE_CHANGED",
        "static_constant_retyped": "VAR_TYPE_CHANGED CONSTANT_CHANGED VAR_VALUE_CHANGED",
        "constructor_explicit": "CTOR_EXPLICIT_ADDED",
    }
    for name, (old, new, breaks) in members.items():
        ctor = "$::$() : v(0) {}" + (
            "\n$::$(int n) : v(n) {}" if name == "constructor_explicit" else ""
        )
        for label in ("private", "public"):
            seen = breaks if label == "public" else "none"

            def cls(member: str) -> Form:
                return Form(
                    f"class $ {{ {label}: {member} public: $(); int v; }};",
                    ctor,
                    use[name] if label == "public" else "$ s; r = s.v;",
                )

            other = "public" if label == "private" else "private"
            sibling = (
                f"cxx_{other}_{name}"
                if breaks != "none"
                else f"cxx_public_{'inline_method_retyped'}"
            )
            out.append(
                Step(
                    f"cxx_{label}_{name}",
                    "private_member_edit"
                    if label == "private"
                    else "unexported_member_edit",
                    cls(old),
                    cls(new),
                    seen,
                    "no client can name the private member"
                    if label == "private"
                    else "the member is public and header-only: sources see the change, "
                    "old programs carry their own copy",
                    kinds=(kinds[name],) if seen != "none" else (),
                    sibling=sibling,
                    verdict=("API_BREAK", "BREAKING")
                    if seen != "none" and name == "nested_enum_renumbered"
                    else ("NO_CHANGE", "API_BREAK")
                    if name == "inline_method_const" and label == "public"
                    else None,
                    silent="a rebuilt client prints another value"
                    if name == "nested_enum_renumbered"
                    else "",
                    constructs=("class",),
                    point={"member": name, "access": label},
                )
            )
    out.append(
        Step(
            "cxx_inline_method_became_static",
            "unexported_member_edit",
            Form(
                "struct $ { int f(int a) { return a; } int v; };",
                "",
                "int ($::*f)(int) = &$::f; $ s; r = (s.*f)(3);",
            ),
            Form("struct $ { static int f(int a) { return a; } int v; };"),
            "source",
            "the member's pointer type changes; nothing was exported",
            kinds=("FUNC_STATIC_CHANGED INLINE_FUNCTION_REMOVED",),
            sibling="cxx_public_inline_method_const",
            constructs=("class",),
        )
    )
    return out


# --- names that move and stay reachable ----------------------------------------


def _namespace_steps() -> list[Step]:
    out: list[Step] = []
    entities = {
        "struct": ("struct S {{ int a; }};", "$_n::S v; v.a = 3; r = v.a;"),
        "enum": ("enum class S {{ A = 3 }};", "r = (int)$_n::S::A;"),
        "function": ("inline int S(int v) {{ return v; }}", "r = $_n::S(3);"),
        "constant": ("constexpr int S = 3;", "r = $_n::S;"),
        "class_template": (
            "template <class T> struct S {{ T a; }};",
            "$_n::S<int> v; v.a = 3; r = v.a;",
        ),
        "function_template": (
            "template <class T> T S(T v) {{ return v; }}",
            "r = $_n::S(3);",
        ),
    }
    construct = {
        "struct": "struct",
        "enum": "enum_class",
        "function": "inline_function",
        "constant": "header_constant",
        "class_template": "template",
        "function_template": "template",
    }
    classes = {
        "struct": ("struct/declaration_text_only", "struct/record_removed"),
        "enum": ("enum_class/enum_added", "enum_class/enum_removed"),
        "class_template": ("template/template_added", "template/template_removed"),
        "function_template": ("template/template_added", "template/template_removed"),
    }
    gone = (
        "TYPE_REMOVED FUNC_REMOVED INLINE_FUNCTION_REMOVED VAR_REMOVED "
        "CONSTANT_REMOVED UNINSTANTIATED_TEMPLATE_REMOVED INLINE_NAMESPACE_MOVED "
        "SYMBOL_RENAMED_BATCH",
    )
    for entity, (decl, client) in entities.items():
        body = decl.format()
        old = Form(f"namespace $_n {{ {body} }}", "", client)
        fixture = f"cxx_moved_{entity}"
        keeps = {
            "using_declaration": f"namespace $_m {{ {body} }}\nnamespace $_n {{ using $_m::S; }}",
            "using_directive": f"namespace $_m {{ {body} }}\n"
            "namespace $_n { using namespace $_m; }",
            "inline_namespace": f"namespace $_n {{ inline namespace v1 {{ {body} }} }}",
        }
        kept, removed = classes.get(entity, ("", ""))
        for how, header in keeps.items():
            out.append(
                Step(
                    f"{fixture}_kept_by_{how}",
                    "moved_and_reexported",
                    old,
                    Form(header),
                    "none",
                    "the old qualified name still finds the entity, and no exported "
                    "symbol names it",
                    sibling=f"{fixture}_name_gone",
                    verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                    constructs=(construct[entity],),
                    edit_classes=(kept,) if kept else (),
                    fixture=fixture,
                    point={"entity": entity, "kept_by": how},
                )
            )
        out.append(
            Step(
                f"{fixture}_name_gone",
                "moved_and_reexported",
                old,
                Form(f"namespace $_m {{ {body} }}"),
                "source",
                "the old qualified name finds nothing",
                kinds=gone,
                sibling=f"{fixture}_kept_by_using_declaration",
                constructs=(construct[entity],),
                edit_classes=(removed,) if removed else (),
                fixture=fixture,
                point={"entity": entity, "kept_by": "nothing"},
            )
        )
    f = "int f(int v);"

    def versions(header: str, *spaces: str) -> Form:
        return Form(
            header,
            "\n".join(f"int {s}::f(int v) {{ return v; }}" for s in spaces),
            "r = $_n::f(1);",
        )

    old = versions(f"namespace $_n {{ inline namespace v1 {{ {f} }} }}", "$_n::v1")
    out += [
        Step(
            "cxx_version_namespace_added_beside",
            "version_namespace",
            old,
            versions(
                f"namespace $_n {{ namespace v1 {{ {f} }} inline namespace v2 {{ {f} }} }}",
                "$_n::v1",
                "$_n::v2",
            ),
            "none",
            "every v1 symbol stays; a rebuild picks v2",
            sibling="cxx_version_namespace_replaced",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("inline_namespace",),
            fixture="cxx_version_namespace",
        ),
        Step(
            "cxx_version_namespace_replaced",
            "version_namespace",
            old,
            versions(f"namespace $_n {{ inline namespace v2 {{ {f} }} }}", "$_n::v2"),
            "binary",
            "the v1 symbol an old client imports is gone",
            kinds=(
                "INLINE_NAMESPACE_VERSION_BUMPED INLINE_NAMESPACE_MOVED FUNC_REMOVED "
                "FUNC_LIKELY_RENAMED",
            ),
            sibling="cxx_version_namespace_added_beside",
            constructs=("inline_namespace",),
            fixture="cxx_version_namespace",
        ),
    ]
    c_in_ns = Form(
        'namespace $_n { extern "C" int $(int v); }',
        'extern "C" int $_n::$(int v) { return v; }',
        "r = $_n::$(3);",
    )
    out += [
        Step(
            "cxx_c_function_left_namespace",
            "c_function_in_namespace",
            c_in_ns,
            Form('extern "C" int $(int v);', 'extern "C" int $(int v) { return v; }'),
            "source",
            "the symbol is the same; `ns::f` finds nothing",
            kinds=("USING_DECLARATION_REMOVED FUNC_REMOVED DECLARATION_RENAMED",),
            sibling="cxx_c_function_also_global",
            edit_classes=("function/function_renamed",),
            fixture="cxx_c_function",
        ),
        Step(
            "cxx_c_function_also_global",
            "c_function_in_namespace",
            c_in_ns,
            Form(c_in_ns.header + '\nextern "C" int $(int v);', c_in_ns.source),
            "none",
            "one function under two names",
            sibling="cxx_c_function_left_namespace",
            edit_classes=("function/function_added",),
            fixture="cxx_c_function",
        ),
    ]
    return out


# --- constants and functions a client evaluates ------------------------------------


def _constant_steps() -> list[Step]:
    out: list[Step] = []
    places = {
        "namespace": ("constexpr int $_k = {V};", "$_k"),
        "class": ("struct $ {{ static constexpr int k = {V}; }};", "$::k"),
        "class_template": (
            "template <class T> struct $_t {{ static constexpr int k = {V}; }};",
            "$_t<int>::k",
        ),
    }
    for place, (decl, name) in places.items():
        old = Form(decl.format(V="4"), "", f"r = {name};")
        fixture = f"cxx_constant_{place}"
        # A type of its own in the class template keeps the pattern unevaluated.
        for how, text in (("product", "2 * 2"), ("shift", "1 << 2"), ("suffix", "4U")):
            out.append(
                Step(
                    f"{fixture}_respelled_{how}",
                    "constant_respelled",
                    old,
                    Form(decl.format(V=text)),
                    "none",
                    "the constant expression has the same value and type",
                    sibling=f"{fixture}_changed",
                    constructs=("header_constant",),
                    fixture=fixture,
                    point={"place": place, "spelling": how},
                )
            )
        out.append(
            Step(
                f"{fixture}_changed",
                "constant_respelled",
                old,
                Form(decl.format(V="2 * 3")),
                "source",
                "a rebuilt client gets another number",
                kinds=(
                    "CONSTANT_CHANGED VAR_VALUE_CHANGED CONSTEXPR_VALUE_CHANGED "
                    "TEMPLATE_BODY_CHANGED",
                ),
                sibling=f"{fixture}_respelled_product",
                verdict=("COMPATIBLE_WITH_RISK", "API_BREAK"),
                silent="sources compile: the rebuilt value differs",
                constructs=("header_constant",),
                fixture=fixture,
                point={"place": place, "spelling": "another_value"},
            )
        )
    through = Form(
        "constexpr int $_mk(int v) { return v + 1; }\nconstexpr int $_k = $_mk(1);",
        "",
        "r = $_k;",
    )
    out += [
        Step(
            "cxx_constant_function_body_changed",
            "constant_respelled",
            through,
            Form(through.header.replace("v + 1", "v + 2")),
            "source",
            "the initializer's text is the same and its value is another",
            kinds=("CONSTANT_CHANGED VAR_VALUE_CHANGED CONSTEXPR_VALUE_CHANGED",),
            sibling="cxx_constant_function_body_respelled",
            verdict=("COMPATIBLE_WITH_RISK", "API_BREAK"),
            silent="sources compile: the rebuilt value differs",
            constructs=("header_constant",),
            fixture="cxx_constant_function",
        ),
        Step(
            "cxx_constant_function_body_respelled",
            "constant_respelled",
            through,
            Form(through.header.replace("v + 1", "1 + v")),
            "none",
            "the function computes the same value",
            sibling="cxx_constant_function_body_changed",
            constructs=("header_constant",),
            fixture="cxx_constant_function",
        ),
    ]
    enum, member = (
        "struct $ { enum { kSize = 4 }; };",
        "struct $ { static constexpr int kSize = 4; };",
    )
    use = "r = $::kSize;"
    for name, a, b in (
        ("enumerator_to_constexpr", enum, member),
        ("constexpr_to_enumerator", member, enum),
    ):
        out += [
            Step(
                f"cxx_member_constant_{name}",
                "constant_form",
                Form(a, "", use),
                Form(b),
                "none",
                "the member keeps its name and value",
                kinds=("PUBLIC_CONSTANT_FORM_CHANGED",),
                sibling=f"cxx_member_constant_{name}_other_value",
                verdict=("COMPATIBLE", "COMPATIBLE_WITH_RISK"),
                constructs=("header_constant",),
                fixture=f"cxx_member_constant_{name}",
            ),
            Step(
                f"cxx_member_constant_{name}_other_value",
                "constant_form",
                Form(a, "", use),
                Form(b.replace("4", "8")),
                "source",
                "the form changes and the value with it",
                kinds=(
                    "CONSTANT_CHANGED CONSTANT_REMOVED TYPE_REMOVED VAR_REMOVED "
                    "ENUM_MEMBER_REMOVED",
                ),
                sibling=f"cxx_member_constant_{name}",
                silent="sources compile: the rebuilt value differs",
                constructs=("header_constant",),
                fixture=f"cxx_member_constant_{name}",
            ),
        ]
    version = 'constexpr char $_v[] = "1.9.0";'
    out += [
        Step(
            "cxx_version_string_grew",
            "constant_retyped",
            Form(version, "", "r = (int)sizeof($_v);"),
            Form(version.replace("1.9.0", "1.10.0")),
            "source",
            "each client compiled its own copy: no object and no symbol of the library "
            "changes",
            kinds=("CONSTANT_CHANGED VAR_VALUE_CHANGED VAR_TYPE_CHANGED",),
            sibling="cxx_version_string_added",
            silent="sources compile; value and array type differ",
            constructs=("header_constant",),
            fixture="cxx_version_string",
        ),
        Step(
            "cxx_version_string_added",
            "constant_retyped",
            Form(version, "", "r = (int)sizeof($_v);"),
            Form(version + '\nconstexpr char $_n[] = "lib";'),
            "none",
            "a second constant",
            sibling="cxx_version_string_grew",
            constructs=("header_constant",),
            fixture="cxx_version_string",
        ),
        Step(
            "cxx_constant_retyped",
            "constant_retyped",
            Form("constexpr int $_k = 4;", "", "const int *p = &$_k; r = *p;"),
            Form("constexpr long $_k = 4;"),
            "source",
            "the constant's type is part of what sources see, and of nothing else",
            kinds=("CONSTANT_CHANGED VAR_VALUE_CHANGED VAR_TYPE_CHANGED",),
            sibling="cxx_constant_namespace_respelled_product",
            constructs=("header_constant",),
        ),
    ]
    linkages = {
        "static_inline": "static inline int $(int v) { return v + 1; }",
        "inline": "inline int $(int v) { return v + 1; }",
        "constexpr": "constexpr int $(int v) { return v + 1; }",
    }
    for a, b in (
        ("static_inline", "inline"),
        ("inline", "static_inline"),
        ("static_inline", "constexpr"),
    ):
        out.append(
            Step(
                f"cxx_helper_{a}_to_{b}",
                "helper_linkage",
                Form(linkages[a], "", "r = $(2);"),
                Form(linkages[b]),
                "none",
                "the helper was never exported and keeps its name and signature",
                sibling="cxx_helper_removed",
                verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                constructs=("inline_function",),
                fixture=f"cxx_helper_{a}",
                point={"from": a, "to": b},
            )
        )
    out.append(
        Step(
            "cxx_helper_removed",
            "helper_linkage",
            Form(linkages["inline"], "", "r = $(2);"),
            Form("inline int $_other(int v) { return v + 1; }"),
            "source",
            "the name is gone",
            kinds=("INLINE_FUNCTION_REMOVED DECLARATION_RENAMED",),
            sibling="cxx_helper_inline_to_static_inline",
            constructs=("inline_function",),
            fixture="cxx_helper_inline",
        )
    )
    for before in ("constexpr", "inline"):
        old = Form(linkages[before], "", "int v = 2; r = $(v);")
        out += [
            Step(
                f"cxx_{before}_became_consteval",
                "immediate_function",
                old,
                Form("consteval int $(int v) { return v + 1; }"),
                "source",
                "a call with a run-time argument no longer compiles ([expr.const])",
                kinds=("FUNC_BECAME_CONSTEVAL",),
                sibling=f"cxx_{before}_function_gained_overload",
                since=202002,
                constructs=("inline_function",),
                fixture=f"cxx_immediate_{before}",
                point={"from": before},
            ),
            Step(
                f"cxx_{before}_function_gained_overload",
                "immediate_function",
                old,
                Form(
                    linkages[before]
                    + "\nconsteval int $(const char *s) { return s[0]; }"
                ),
                "none",
                "the immediate function is another overload",
                sibling=f"cxx_{before}_became_consteval",
                verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                since=202002,
                constructs=("inline_function",),
                fixture=f"cxx_immediate_{before}",
                point={"from": before},
            ),
        ]
    out += _function_type_steps()
    return out


def _function_type_steps() -> list[Step]:
    literal = Form(
        'long double operator""_$(long double v);',
        'long double operator""_$(long double v) { return v * 2; }',
        "r = (int)(1.5_$);",
    )
    deduced = Form(
        "inline int $_h() { return 1; }\nauto $() -> decltype($_h());",
        "auto $() -> decltype($_h()) { return 3; }",
        "r = (int)$();",
    )
    sign = Form(
        "enum $_e : int { $_A, $_B };\nint $($_e v);",
        "int $($_e v) { return (int)v; }",
        "r = ($_B - 2) < 0; r += $($_A);",
    )
    scoped = Form(
        "enum class $_e : int { $_A, $_B };\nint $($_e v);",
        "int $($_e v) { return (int)v; }",
        "r = (static_cast<__underlying_type($_e)>($_e::$_B) - 2) < 0; "
        "r += $($_e::$_A);",
    )
    moved = Form(
        "struct $ { $(); $($ &&) noexcept; int v; };",
        "$::$() : v(3) {}\n$::$($ &&o) noexcept : v(o.v) {}",
        "$ s; r = s.v;",
    )
    return [
        Step(
            "cxx_literal_operator_result_retyped",
            "literal_operator",
            literal,
            Form(
                'double operator""_$(long double v);',
                'double operator""_$(long double v) { return (double)v * 2; }',
            ),
            "binary",
            "the symbol names the parameters only; the result comes back in another "
            "register",
            kinds=("FUNC_RETURN_CHANGED",),
            sibling="cxx_literal_operator_parameter_renamed",
            edit_classes=("function/return_retyped",),
            fixture="cxx_literal_operator",
        ),
        Step(
            "cxx_literal_operator_parameter_renamed",
            "literal_operator",
            literal,
            Form(literal.header.replace(" v)", " value)"), literal.source),
            "none",
            "a parameter's name is not part of the interface",
            sibling="cxx_literal_operator_result_retyped",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            edit_classes=("function/param_renamed",),
            fixture="cxx_literal_operator",
        ),
        Step(
            "cxx_inline_literal_operator_renamed",
            "literal_operator",
            Form(
                'constexpr long double operator""_$(long double v) { return v * 2; }',
                "",
                "r = (int)(1.5_$);",
            ),
            Form(
                'constexpr long double operator""_$x(long double v) { return v * 2; }'
            ),
            "source",
            "the suffix finds nothing",
            kinds=("INLINE_FUNCTION_REMOVED DECLARATION_RENAMED",),
            sibling="cxx_literal_operator_parameter_renamed",
            constructs=("inline_function",),
        ),
        Step(
            "cxx_decltype_operand_retyped",
            "decltype_result",
            deduced,
            Form(
                deduced.header.replace(
                    "inline int $_h() { return 1; }",
                    "inline double $_h() { return 1; }",
                ),
                deduced.source,
            ),
            "binary",
            "the operand's text is the same and its type is another: the result "
            "changes registers under one symbol",
            kinds=("FUNC_RETURN_CHANGED",),
            sibling="cxx_decltype_result_spelled_out",
            edit_classes=("function/return_retyped",),
            fixture="cxx_decltype_result",
        ),
        Step(
            "cxx_decltype_result_spelled_out",
            "decltype_result",
            deduced,
            Form(
                "inline int $_h() { return 1; }\nint $();",
                "int $() { return 3; }",
            ),
            "none",
            "decltype named the same type",
            sibling="cxx_decltype_operand_retyped",
            edit_classes=("function/declaration_text_only",),
            fixture="cxx_decltype_result",
        ),
        Step(
            "cxx_unscoped_enum_became_unsigned",
            "enum_signedness",
            sign,
            Form(sign.header.replace(": int", ": unsigned"), sign.source),
            "source",
            "arithmetic on the enumerators promotes to unsigned: a rebuilt client "
            "computes another value",
            kinds=("ENUM_UNDERLYING_SIGNEDNESS_CHANGED",),
            sibling="cxx_unscoped_enum_type_respelled",
            silent="sources compile: the rebuilt value differs",
            constructs=("enum_fixed_underlying",),
            edit_classes=("enum_fixed_underlying/underlying_type_change",),
            fixture="cxx_enum_sign",
        ),
        Step(
            "cxx_unscoped_enum_type_respelled",
            "enum_signedness",
            sign,
            Form(sign.header.replace(": int", ": signed"), sign.source),
            "none",
            "`signed` is `int`",
            sibling="cxx_unscoped_enum_became_unsigned",
            constructs=("enum_fixed_underlying",),
            edit_classes=("enum_fixed_underlying/declaration_text_only",),
            fixture="cxx_enum_sign",
        ),
        Step(
            "cxx_scoped_enum_became_unsigned",
            "enum_signedness",
            scoped,
            Form(scoped.header.replace(": int", ": unsigned"), scoped.source),
            "source",
            "same size; a rebuilt client that reads the underlying value computes "
            "another result",
            kinds=("ENUM_UNDERLYING_SIGNEDNESS_CHANGED",),
            sibling="cxx_scoped_enum_type_respelled",
            silent="sources compile: the rebuilt value differs",
            constructs=("enum_class",),
            edit_classes=("enum_class/underlying_type_change",),
            fixture="cxx_scoped_enum_sign",
        ),
        Step(
            "cxx_scoped_enum_type_respelled",
            "enum_signedness",
            scoped,
            Form(scoped.header.replace(": int", ""), scoped.source),
            "none",
            "a scoped enum's underlying type is int when none is written",
            sibling="cxx_scoped_enum_became_unsigned",
            constructs=("enum_class",),
            edit_classes=("enum_class/declaration_text_only",),
            fixture="cxx_scoped_enum_sign",
        ),
        Step(
            "cxx_move_constructor_lost_noexcept",
            "constructor_noexcept",
            moved,
            Form(
                moved.header.replace(" noexcept", ""),
                moved.source.replace(" noexcept", ""),
            ),
            "source",
            "std::vector copies instead of moving, and noexcept() flips",
            kinds=("FUNC_NOEXCEPT_REMOVED",),
            sibling="cxx_move_constructor_noexcept_true",
            verdict=("COMPATIBLE_WITH_RISK", "API_BREAK"),
            silent="only code that asks `noexcept()` or asserts it stops compiling",
            edit_classes=("function/exception_spec_change",),
            fixture="cxx_move_constructor",
        ),
        Step(
            "cxx_move_constructor_noexcept_true",
            "constructor_noexcept",
            moved,
            Form(
                moved.header.replace(" noexcept", " noexcept(true)"),
                moved.source,
            ),
            "none",
            "noexcept(true) is noexcept",
            sibling="cxx_move_constructor_lost_noexcept",
            edit_classes=("function/declaration_text_only",),
            fixture="cxx_move_constructor",
        ),
    ]


CXX_COMMON = Seed(
    name="cxx_common",
    lang="c++",
    steps=(
        *record_steps("c++"),
        *_spelling_steps(),
        *_member_steps(),
        *_base_steps(),
        *_virtual_steps(),
        *_access_steps(),
        *_namespace_steps(),
        *_constant_steps(),
        *template_steps(),
        *included_steps("cxx"),
    ),
    included={
        "cxx_rec_included_header": included_accessors("cxx"),
        **dict.fromkeys(included_fixtures("cxx"), ""),
    },
)
