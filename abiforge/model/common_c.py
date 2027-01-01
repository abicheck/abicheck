"""Common C edits: respelled slots, reserved space, constants, linkage, symbols.

Each family states its edits once and crosses them with the places they occur
in (``slots``, ``shapes``, ``forms``). See ``common_edits`` for the terms.
"""

from __future__ import annotations

from dataclasses import replace

from abiforge.model.common_edits import (
    ENUMERATOR_VALUE_VERDICT,
    RESPELLED,
    Form,
    Seed,
    Step,
    pair,
)
from abiforge.model.common_more import (
    accessor_steps,
    callback_member_steps,
    enum_representation_steps,
    flexible_tail_steps,
    included_fixtures,
    included_steps,
)
from abiforge.model.common_names import alias_definition_steps
from abiforge.model.common_reach import reach_steps
from abiforge.model.common_records import included_accessors, record_steps

_X86 = frozenset({"x86_64", "amd64"})

# --- one type under two names, in every slot that can hold it ----------------

#: slot -> (header, source, client); ``{T}`` is the spelled element type. Each
#: client passes or reads two elements, so another element width shows.
_SLOTS: dict[str, tuple[str, str, str, str]] = {
    "pointer_parameter": (
        "int $(const {T} *p);",
        "int $(const {T} *p) {{ return p[1]; }}",
        "unsigned char b[4] = {{1, 2, 3, 4}}; r = $((const void *)b);",
        "FUNC_PARAMS_CHANGED",
    ),
    "pointer_result": (
        "const {T} *$(void);",
        "const {T} *$(void) {{ static const {T} b[4] = {{1, 2, 3, 4}}; return b; }}",
        "r = $()[1];",
        "FUNC_RETURN_CHANGED",
    ),
    "field": (
        "struct $ {{ {T} a; {T} b; }};\nconst struct $ *$_new(void);",
        "const struct $ *$_new(void) {{ static const struct $ v = {{1, 2}}; return &v; }}",
        "r = $_new()->b;",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    "array_field": (
        "struct $ {{ {T} a[4]; }};\nconst struct $ *$_new(void);",
        "const struct $ *$_new(void) {{ static const struct $ v = {{{{1, 2, 3, 4}}}}; return &v; }}",
        "r = $_new()->a[1];",
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    "variable": (
        "extern {T} $[4];",
        "{T} $[4] = {{1, 2, 3, 4}};",
        "r = $[1];",
        "VAR_TYPE_CHANGED",
    ),
    "callback_parameter": (
        "typedef int (*$_cb)(const {T} *p);\nint $($_cb f);",
        "int $($_cb f) {{ static const {T} b[4] = {{1, 2, 3, 4}}; return f(b); }}",
        "r = $($_read);",
        "FUNC_PARAMS_CHANGED TYPEDEF_BASE_CHANGED",
    ),
}


#: slot -> what a respelling and a retyping are to the construct holding the slot.
_SLOT_CLASSES = {
    "pointer_parameter": ("function/declaration_text_only", "function/param_retyped"),
    "pointer_result": ("function/declaration_text_only", "function/return_retyped"),
    "field": ("struct/declaration_text_only", "struct/retype_grows"),
    "array_field": ("struct/declaration_text_only", "struct/retype_grows"),
    "variable": (*RESPELLED, "variable/size_grows"),
    "callback_parameter": ("function/declaration_text_only", "function/param_retyped"),
}


def _slot(slot: str, spelled: str, before: str = "") -> Form:
    header, source, client, _ = _SLOTS[slot]
    decl = (
        "static int $_read(const unsigned char *p) { return p[1]; }"
        if slot == "callback_parameter"
        else ""
    )
    return Form(
        (before + "\n" if before else "") + header.format(T=spelled),
        source.format(T=spelled),
        client.format(),
        decl,
    )


#: new spelling -> declarations it needs. All of them are ``unsigned char``.
_RESPELLINGS: dict[str, tuple[str, str]] = {
    "stdint": ("uint8_t", ""),
    "alias_chain": ("$_b1", "typedef unsigned char $_b0;\ntypedef $_b0 $_b1;"),
}


def _slot_steps() -> list[Step]:
    out: list[Step] = []
    for slot, (_, _, _, kinds) in _SLOTS.items():
        old = _slot(slot, "unsigned char")
        name = f"c_spell_{slot}"
        for how, (spelled, before) in _RESPELLINGS.items():
            out.append(
                Step(
                    f"{name}_{how}",
                    "respelled_type",
                    old,
                    _slot(slot, spelled, before),
                    "none",
                    "an alias names the same type (C17 6.7.8p3)",
                    sibling=f"{name}_widened",
                    edit_classes=(_SLOT_CLASSES[slot][0],),
                    fixture=name,
                    point={"slot": slot, "spelling": how},
                )
            )
        out.append(
            Step(
                f"{name}_widened",
                "respelled_type",
                old,
                _slot(slot, "uint16_t"),
                "binary",
                "another fixed-width alias is another type: elements are twice as far apart",
                kinds=(kinds,),
                sibling=f"{name}_stdint",
                edit_classes=(_SLOT_CLASSES[slot][1],),
                fixture=name,
                point={"slot": slot, "spelling": "another_width"},
            )
        )
    # The last use of a system typedef leaves the header: the system header
    # still declares it, and it was never this library's to remove.
    out.append(
        Step(
            "c_system_typedef_last_use_gone",
            "system_typedef_unmentioned",
            Form(
                "int $(uint_least16_t v);",
                "int $(uint_least16_t v) { return v; }",
                "r = $(3);",
            ),
            Form(
                "int $(unsigned short v);",
                "int $(unsigned short v) { return v; }",
                "",
            ),
            "none",
            "the same type; <stdint.h> still declares the name for every client",
            sibling="c_own_typedef_removed",
            edit_classes=("function/declaration_text_only",),
        )
    )
    out.append(
        Step(
            "c_own_typedef_removed",
            "system_typedef_unmentioned",
            Form(
                "typedef unsigned short $_t;\nint $($_t v);",
                "int $($_t v) { return v; }",
                "$_t v = 3; r = $(v);",
            ),
            Form(
                "int $(unsigned short v);",
                "int $(unsigned short v) { return v; }",
            ),
            "source",
            "the library's own alias is gone: a client that names it does not compile",
            kinds=("TYPEDEF_REMOVED PUBLIC_TYPEDEF_REMOVED",),
            sibling="c_system_typedef_last_use_gone",
            constructs=("typedef",),
            edit_classes=("typedef/typedef_removed",),
        )
    )
    return out


# --- reserved space ----------------------------------------------------------


def _reserved(body: str, fill: str) -> Form:
    return Form(
        f"struct $ {{ {body} }};\nconst struct $ *$_new(void);\nunsigned long $_size(void);",
        f"const struct $ *$_new(void) {{ static struct $ v; v.a = 1; v.z = 2; {fill} return &v; }}\n"
        "unsigned long $_size(void) { return sizeof(struct $); }",
        "r = $_new()->a * 10 + $_new()->z; r = r * 2 + ($_size() == sizeof(struct $));",
    )


#: name -> (old body, compatible body, overrunning body)
_RESERVED = {
    "array_slot": (
        "int a; int reserved[4]; int z;",
        "int a; int limit; int reserved[3]; int z;",
        "int a; int limit; int reserved[4]; int z;",
    ),
    "padding_bytes": (
        "char a; char _pad[3]; int z;",
        "char a; char flags; char _pad[2]; int z;",
        "char a; int flags; char _pad[3]; int z;",
    ),
    "pointer_slot": (
        "int a; void *reserved[2]; int z;",
        "int a; const char *name; void *reserved[1]; int z;",
        "int a; const char *name; void *reserved[2]; int z;",
    ),
    "callback_slot": (
        "int a; void *reserved1; int z;",
        "int a; int (*notify)(int); int z;",
        "int a; int (*notify)(int); void *more; int z;",
    ),
    "operations_slot": (
        "int a; void (*reserved)(void); int z;",
        "int a; int (*flush)(int); int z;",
        "int a; int (*flush)(int); int (*sync)(int); int z;",
    ),
}


def _reserved_steps() -> list[Step]:
    out = []
    for name, (old, fits, overruns) in _RESERVED.items():
        base = _reserved(old, "")
        out += [
            Step(
                f"c_reserved_{name}_used",
                "reserved_space_used",
                base,
                _reserved(fits, ""),
                "none",
                "the new field lies inside the reserved bytes: size, alignment and "
                "every other offset are unchanged",
                kinds=("USED_RESERVED_FIELD",),
                sibling=f"c_reserved_{name}_overrun",
                verdict=("NO_CHANGE", "COMPATIBLE"),
                edit_classes=("struct/insert_middle_absorbed",),
                fixture=f"c_reserved_{name}",
                point={"region": name},
            ),
            Step(
                f"c_reserved_{name}_overrun",
                "reserved_space_used",
                base,
                _reserved(overruns, ""),
                "binary",
                "the new field does not fit the reserved bytes and moves a named field",
                kinds=("TYPE_FIELD_OFFSET_CHANGED",),
                sibling=f"c_reserved_{name}_used",
                edit_classes=("struct/insert_middle_shifts",),
                fixture=f"c_reserved_{name}",
                point={"region": name},
            ),
        ]
    legacy = _reserved("int a; int legacy; int z;", "v.legacy = 3;")
    out += pair(
        Step(
            "c_field_retired_to_reserved",
            "reserved_space_used",
            replace(legacy, client="r = $_new()->legacy;"),
            _reserved("int a; int reserved; int z;", "v.reserved = 3;"),
            "source",
            "the slot keeps its type and place; only source that names it fails",
            kinds=("FIELD_RENAMED",),
            sibling="c_reserved_slot_named",
            edit_classes=("struct/member_rename",),
        ),
        "c_reserved_slot_named",
        breaks="none",
        why="a reserved slot of the same type gets a name",
        kinds=("USED_RESERVED_FIELD",),
    )
    return out


# --- tags and unnamed enums --------------------------------------------------


def _tag(decl: str, client_type: str) -> Form:
    return Form(
        f"{decl}\nint $_get(const $_t *p);",
        "int $_get(const $_t *p) { return p->a; }",
        f"{client_type} v = {{0}}; v.a = 3; r = $_get(&v);",
    )


def _enum(decl: str) -> Form:
    return Form(decl, "", "r = $_VER * 10 + $_MAX;")


def _tag_steps() -> list[Step]:
    out = [
        *pair(
            Step(
                "c_tag_added",
                "tag_or_name_of_unnamed_type",
                _tag("typedef struct { int a; } $_t;", "$_t"),
                _tag("typedef struct $_t { int a; } $_t;", "struct $_t"),
                "none",
                "a tag for forward declarations: same members, same alias",
                sibling="c_tag_removed",
                edit_classes=("struct/declaration_text_only",),
            ),
            "c_tag_removed",
            breaks="source",
            why="`struct $_t` no longer names the type; the alias and layout stay",
            kinds=("TAG_TYPE_RENAMED TYPE_REMOVED DECLARATION_RENAMED",),
        ),
        Step(
            "c_tag_renamed",
            "tag_or_name_of_unnamed_type",
            _tag("typedef struct _$_t { int a; } $_t;", "struct _$_t"),
            _tag("typedef struct $_s { int a; } $_t;", "struct $_s"),
            "source",
            "only source that spells the old tag fails; C symbols carry no tag",
            kinds=("TAG_TYPE_RENAMED TYPE_REMOVED DECLARATION_RENAMED",),
            sibling="c_tag_added",
            edit_classes=("struct/declaration_text_only",),
        ),
        Step(
            "c_member_struct_tagged",
            "tag_or_name_of_unnamed_type",
            Form(
                "struct $ { int id; struct { int x; int y; } at; };\nint $_get(const struct $ *p);",
                "int $_get(const struct $ *p) { return p->at.y; }",
                "struct $ v = {0}; v.at.y = 3; r = $_get(&v);",
            ),
            Form(
                "struct $ { int id; struct $_at { int x; int y; } at; };\n"
                "int $_get(const struct $ *p);",
                "int $_get(const struct $ *p) { return p->at.y; }",
            ),
            "none",
            "the inline member type gets a tag; its members do not move",
            sibling="c_rec_unnamed_in_struct_swapped",
            edit_classes=("struct/declaration_text_only",),
        ),
    ]
    unnamed = _enum("enum { $_VER = 1, $_MAX = 16 };")
    for how, text in (
        ("tag", "enum $_limits { $_VER = 1, $_MAX = 16 };"),
        ("alias", "typedef enum { $_VER = 1, $_MAX = 16 } $_limits;"),
    ):
        out.append(
            Step(
                f"c_unnamed_enum_given_{how}",
                "tag_or_name_of_unnamed_type",
                unnamed,
                _enum(text),
                "none",
                "every constant keeps its name, scope and value",
                sibling="c_unnamed_enum_constant_removed",
                edit_classes=RESPELLED,
                fixture="c_unnamed_enum",
            )
        )
    out.append(
        Step(
            "c_unnamed_enum_constant_removed",
            "tag_or_name_of_unnamed_type",
            unnamed,
            _enum("enum $_limits { $_VER = 1 };"),
            "source",
            "a constant is gone: a client that names it does not compile",
            kinds=("TYPE_REMOVED ENUM_MEMBER_REMOVED CONSTANT_REMOVED",),
            sibling="c_unnamed_enum_given_tag",
            constructs=("enum",),
            edit_classes=("enum/enumerator_removed",),
            fixture="c_unnamed_enum",
        )
    )

    def member(enumerators: str) -> Form:
        return Form(
            f"struct $ {{ enum {{ {enumerators} }} st; }};\nconst struct $ *$_new(void);",
            "const struct $ *$_new(void) { static struct $ v; v.st = $_RUN; return &v; }",
            "r = $_new()->st == $_RUN;",
        )

    base = member("$_IDLE, $_RUN")
    out += [
        Step(
            "c_member_enum_inserted",
            "unnamed_enum_of_member",
            base,
            member("$_IDLE, $_INIT, $_RUN"),
            "binary",
            "an insertion renumbers the enumerators after it",
            kinds=("ENUM_MEMBER_VALUE_CHANGED ENUM_LAST_MEMBER_VALUE_CHANGED",),
            sibling="c_member_enum_appended",
            constructs=("enum",),
            edit_classes=("enum/enumerator_inserted",),
            fixture="c_member_enum",
        ),
        Step(
            "c_member_enum_appended",
            "unnamed_enum_of_member",
            base,
            member("$_IDLE, $_RUN, $_DONE"),
            "none",
            "the existing enumerators keep their values",
            sibling="c_member_enum_inserted",
            constructs=("enum",),
            edit_classes=("enum/enumerator_appended",),
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            fixture="c_member_enum",
        ),
    ]
    union = Form(
        "union $ { int i; float f; };\nint $_get(const union $ *p);",
        "int $_get(const union $ *p) { return p->i; }",
        "union $ v; v.i = 3; r = $_get(&v); v.f = 0;",
    )
    out += [
        Step(
            "c_union_member_renamed",
            "member_of_union_renamed",
            union,
            Form(union.header.replace("float f", "float g"), union.source),
            "source",
            "the member keeps its type and place under another name",
            kinds=("FIELD_RENAMED",),
            sibling="c_union_member_respelled",
            edit_classes=("union/union_member_renamed",),
            fixture="c_union_member",
        ),
        Step(
            "c_union_member_respelled",
            "member_of_union_renamed",
            union,
            Form(union.header.replace("int i", "signed int i"), union.source),
            "none",
            "`signed int` is `int`",
            sibling="c_union_member_renamed",
            edit_classes=RESPELLED,
            fixture="c_union_member",
        ),
    ]
    return out


# --- constants a header compiles into its clients ----------------------------

#: shape -> (old value, other value, the old value spelled another way)
_MACROS: dict[str, tuple[str, str, str]] = {
    "negative": ("(-5)", "(-6)", "(-(5))"),
    "large": ("0x10000", "0x20000", "65536"),
    "shifted": ("(1u << 3)", "(1u << 4)", "8u"),
    "suffixed": ("4096UL", "8192UL", "0x1000UL"),
    "cast": ("((int)1)", "((int)2)", "((int)(1))"),
    "sum": ("(4 + 1)", "(4 + 2)", "(4+1)"),
}


def _form_change(old: str, new: str) -> tuple[str, ...]:
    """What a constant's declaration loses and gains when its form changes."""
    if old == "macro":
        return ("header_constant/macro_became_constant",)
    gone = {"enumerator": "enum/enum_removed", "const": "variable/variable_removed"}
    came = {"macro": "header_constant/macro_added", "const": "variable/variable_added"}
    return (came[new], gone[old])


def _constant_steps() -> list[Step]:
    out: list[Step] = []

    def macro(value: str, name: str = "$_VALUE") -> Form:
        return Form(
            f"#define {name} {value}\nint $_is(long v);",
            f"int $_is(long v) {{ return v == (long)({value}); }}",
            f"r = $_is((long){name});",
        )

    for shape, (old, other, respelled) in _MACROS.items():
        fixture = f"c_macro_{shape}"
        out += [
            Step(
                f"{fixture}_changed",
                "public_macro_value",
                macro(old),
                macro(other),
                "binary",
                "clients compiled the old value in and the library tests the new one",
                kinds=("PUBLIC_MACRO_VALUE_CHANGED CONSTANT_CHANGED",),
                sibling=f"{fixture}_respelled",
                verdict=("API_BREAK", "BREAKING"),
                edit_classes=("header_constant/macro_value_changed",),
                fixture=fixture,
                point={"shape": shape, "edit": "value"},
            ),
            Step(
                f"{fixture}_respelled",
                "public_macro_value",
                macro(old),
                macro(respelled),
                "none",
                "the constant expression has the same value",
                sibling=f"{fixture}_changed",
                verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                edit_classes=("header_constant/macro_respelled",),
                fixture=fixture,
                point={"shape": shape, "edit": "spelling"},
            ),
        ]
    text = Form(
        '#define $_PATH "/dev/a"\nint $_is(const char *s);',
        "int $_is(const char *s) { return s[5] == 'a'; }",
        "r = $_is($_PATH);",
    )
    lower = macro("10", "$_max")
    out += [
        Step(
            "c_macro_string_changed",
            "public_macro_value",
            text,
            Form(
                text.header.replace("/dev/a", "/dev/b"),
                text.source.replace("'a'", "'b'"),
            ),
            "binary",
            "clients pass the old string",
            kinds=("PUBLIC_MACRO_VALUE_CHANGED CONSTANT_CHANGED",),
            sibling="c_macro_added",
            verdict=("API_BREAK", "BREAKING"),
            edit_classes=("header_constant/macro_value_changed",),
            point={"shape": "string", "edit": "value"},
        ),
        Step(
            "c_macro_lowercase_changed",
            "public_macro_value",
            lower,
            macro("20", "$_max"),
            "binary",
            "the case of a macro's name says nothing about its audience",
            kinds=("PUBLIC_MACRO_VALUE_CHANGED CONSTANT_CHANGED",),
            sibling="c_macro_added",
            verdict=("API_BREAK", "BREAKING"),
            edit_classes=("header_constant/macro_value_changed",),
            fixture="c_macro_lowercase",
            point={"shape": "lowercase", "edit": "value"},
        ),
        Step(
            "c_macro_removed",
            "public_macro_value",
            lower,
            Form("int $_is(long v);", lower.source),
            "source",
            "a client that names the macro does not compile",
            kinds=("PUBLIC_MACRO_REMOVED CONSTANT_REMOVED",),
            sibling="c_macro_added",
            edit_classes=("header_constant/macro_removed",),
            fixture="c_macro_lowercase",
            point={"shape": "lowercase", "edit": "removed"},
        ),
        Step(
            "c_macro_added",
            "public_macro_value",
            lower,
            Form(lower.header + "\n#define $_min (-1)", lower.source),
            "none",
            "a new name beside the old one",
            sibling="c_macro_removed",
            verdict=("NO_CHANGE", "COMPATIBLE"),
            edit_classes=("header_constant/macro_added",),
            fixture="c_macro_lowercase",
            point={"shape": "lowercase", "edit": "added"},
        ),
    ]

    def real(value: str) -> Form:
        return Form(
            f"#define $_RATE {value}\nint $_is(double v);",
            f"int $_is(double v) {{ return v == {value}; }}",
            "r = $_is($_RATE);",
        )

    # A header that starts to include another one brings its macros along.
    wider = macro("1", "$_MAX")
    include = "#include <limits.h>\n"
    for shape, old, changed, kept in (
        ("floating", real("3.25"), real("3.5"), real("(3.0 + 0.25)")),
        (
            "beside_new_include",
            wider,
            Form(include + macro("2", "$_MAX").header, macro("2").source),
            Form(include + wider.header, wider.source),
        ),
        # Its text belongs in the header that the public one includes.
        ("in_included_header", wider, macro("2", "$_MAX"), macro("0x1", "$_MAX")),
    ):
        fixture = f"c_macro_{shape}"
        out += [
            Step(
                f"{fixture}_{how}",
                "public_macro_value",
                old,
                new,
                breaks,
                why,
                kinds=("PUBLIC_MACRO_VALUE_CHANGED CONSTANT_CHANGED",)
                if breaks != "none"
                else (),
                sibling=f"{fixture}_{other}",
                verdict=("API_BREAK", "BREAKING")
                if breaks != "none"
                else ("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                edit_classes=(
                    "header_constant/macro_value_changed"
                    if breaks != "none"
                    else "header_file/include_added"
                    if new.header.startswith("#include")
                    else "header_constant/macro_respelled",
                ),
                fixture=fixture,
                point={"shape": shape, "edit": how},
            )
            for how, new, breaks, why, other in (
                (
                    "changed",
                    changed,
                    "binary",
                    "clients compiled the old value in and the library tests the new one",
                    "kept",
                ),
                (
                    "kept",
                    kept,
                    "none",
                    "the macro's value is the same",
                    "changed",
                ),
            )
        ]
    use = "r = $_LIMIT;"
    # In C a const object is no constant expression (C17 6.6), so an array bound
    # tells the two constant forms from it.
    table = "static int $_table[$_LIMIT];"
    forms = {
        "enumerator": Form("enum { $_LIMIT = 5 };", "", use, table),
        "const": Form("static const int $_LIMIT = 5;", "", use),
        "macro": Form("#define $_LIMIT 5", "", use, table),
    }
    for old_form, new_form in (
        ("enumerator", "macro"),
        ("const", "macro"),
        ("macro", "enumerator"),
        ("macro", "const"),
        ("enumerator", "const"),
    ):
        lost = new_form == "const"
        out.append(
            Step(
                f"c_constant_{old_form}_to_{new_form}",
                "constant_form",
                forms[old_form],
                forms[new_form],
                "source" if lost else "none",
                "in C a const object bounds no array and labels no case"
                if lost
                else "the name keeps its value and its int type in ordinary use; "
                "#ifdef and & are what the new form changes",
                kinds=(
                    "PUBLIC_CONSTANT_FORM_CHANGED PUBLIC_MACRO_REMOVED "
                    "CONSTANT_REMOVED TYPE_REMOVED ENUM_MEMBER_REMOVED"
                    # What replaced the macro's constant expression is none.
                    + (" PUBLIC_MACRO_VALUE_CHANGED" if old_form == "macro" else ""),
                )
                if lost
                else ("PUBLIC_CONSTANT_FORM_CHANGED",),
                sibling={
                    "macro": "c_constant_macro_to_enumerator",
                    "enumerator": "c_constant_enumerator_to_macro",
                }.get(old_form, "")
                if lost
                else f"c_constant_{old_form}_to_other_value",
                verdict=None if lost else ("COMPATIBLE", "COMPATIBLE_WITH_RISK"),
                edit_classes=_form_change(old_form, new_form),
                fixture=f"c_constant_{old_form}",
                point={"from": old_form, "to": new_form},
            )
        )
    for old_form in forms:
        target = forms["macro" if old_form != "macro" else "enumerator"]
        out.append(
            Step(
                f"c_constant_{old_form}_to_other_value",
                "constant_form",
                forms[old_form],
                Form(target.header.replace("5", "6")),
                "source",
                "the form changes and the value with it: a rebuilt client gets another "
                "number",
                kinds=(
                    "PUBLIC_MACRO_VALUE_CHANGED CONSTANT_CHANGED CONSTANT_REMOVED "
                    "TYPE_REMOVED VAR_REMOVED PUBLIC_MACRO_REMOVED "
                    "ENUM_MEMBER_REMOVED ENUM_MEMBER_VALUE_CHANGED",
                ),
                sibling=f"c_constant_{old_form}_to_macro"
                if old_form != "macro"
                else "c_constant_macro_to_enumerator",
                verdict=ENUMERATOR_VALUE_VERDICT if old_form == "enumerator" else None,
                edit_classes=_form_change(
                    old_form, "macro" if old_form != "macro" else "enumerator"
                ),
                fixture=f"c_constant_{old_form}",
                point={"from": old_form, "to": "other_value"},
            )
        )

    for label, declared, literal, other, read in (
        (
            "floating",
            "static const double $_LIMIT = 0.5;",
            "0.5",
            "0.25",
            "r = (int)($_LIMIT * 4);",
        ),
        (
            "string",
            'static const char $_LIMIT[] = "ab";',
            '"ab"',
            '"xb"',
            "r = $_LIMIT[0];",
        ),
    ):
        for value, suffix in ((literal, "macro"), (other, "other_macro")):
            same = value == literal
            out.append(
                Step(
                    f"c_{label}_constant_to_{suffix}",
                    "constant_form",
                    Form(declared, "", read),
                    Form(f"#define $_LIMIT {value}"),
                    "none" if same else "source",
                    "the name keeps its value and its type in ordinary use"
                    if same
                    else "a rebuilt client gets another value",
                    kinds=("PUBLIC_CONSTANT_FORM_CHANGED",)
                    if same
                    else ("CONSTANT_CHANGED CONSTANT_REMOVED VAR_REMOVED",),
                    verdict=("COMPATIBLE", "COMPATIBLE_WITH_RISK") if same else None,
                    sibling=f"c_{label}_constant_to_"
                    + ("other_macro" if same else "macro"),
                    edit_classes=_form_change("const", "macro"),
                    fixture=f"c_constant_{label}",
                    point={"from": label, "to": suffix},
                )
            )

    def version(text: str) -> Form:
        return Form(
            f'static const char $_VERSION[] = "{text}";',
            "",
            "r = (int)sizeof($_VERSION);",
        )

    out += [
        Step(
            "c_version_string_grew",
            "constant_retyped",
            version("1.9"),
            version("1.10"),
            "source",
            "the array has internal linkage: every client compiled its own copy, and "
            "no symbol exists",
            kinds=("CONSTANT_CHANGED VAR_VALUE_CHANGED VAR_TYPE_CHANGED",),
            sibling="c_version_string_added",
            edit_classes=("variable/size_grows",),
            fixture="c_version_string",
        ),
        Step(
            "c_version_string_added",
            "constant_retyped",
            version("1.9"),
            Form(version("1.9").header + '\nstatic const char $_NAME[] = "lib";'),
            "none",
            "a second constant",
            sibling="c_version_string_grew",
            edit_classes=("variable/variable_added",),
            fixture="c_version_string",
        ),
    ]
    return out


# --- linkage of helpers and symbols of functions ------------------------------


def _function_steps() -> list[Step]:
    out: list[Step] = []
    helper = "static __inline__ int $(int v) {{ return v + {N}; }}"
    exported = Form("int $(int v);", "int $(int v) { return v + 1; }", "r = $(2);")
    out += pair(
        Step(
            "c_inline_helper_exported",
            "helper_linkage",
            Form(helper.format(N=1), "", "r = $(2);"),
            exported,
            "none",
            "old clients carry their own copy; new ones call the export",
            sibling="c_export_became_inline_helper",
            edit_classes=("function/became_out_of_line",),
        ),
        "c_export_became_inline_helper",
        breaks="binary",
        why="the export an old client imports is gone",
        kinds=(
            "FUNC_REMOVED FUNC_REMOVED_ELF_ONLY FUNC_VISIBILITY_CHANGED "
            "FUNC_STATIC_CHANGED",
        ),
        constructs=("function",),
        edit_classes=("function/became_inline",),
    )
    # A contract attribute, by spelling. The promise is what matters: a client
    # compiled under noreturn has no code after the call.
    leaves = "{ longjmp(*(jmp_buf *)env, 2); }"
    for attribute, spellings in {
        "const": ("__attribute__((const))",),
        "pure": ("__attribute__((__pure__))",),
        "noreturn": (
            "__attribute__((noreturn))",
            "__attribute__((__noreturn__))",
        ),
    }.items():
        first = spellings[0]
        leaving = attribute == "noreturn"
        decl = "void $(void *env)" if leaving else "int $(int v)"
        include = "#include <setjmp.h>\n" if leaving else ""
        # After a call that cannot return a client has no code of its own.
        with_it = Form(
            f"{decl} {first};",
            f"{include}{decl} {leaves if leaving else '{ return v + 1; }'}",
            "if (setjmp($_env) != 0) r = 2; else { $(&$_env); r = 5; }"
            if leaving
            else "r = $(2);",
            f"{include}static jmp_buf $_env;" if leaving else "",
        )
        without = Form(
            f"{decl};",
            f"{decl} {{ (void)env; }}" if leaving else with_it.source,
        )
        fixture = f"c_attribute_{attribute}"
        out.append(
            Step(
                f"{fixture}_removed",
                "function_contract_attribute",
                with_it,
                without,
                "binary" if leaving else "source",
                "the function returns into an old client that has no code after the call"
                if leaving
                else "clients were compiled on the promise and may have dropped a call",
                kinds=("FUNC_CONTRACT_ATTRIBUTE_REMOVED",),
                sibling=f"{fixture}_respelled",
                # The header says that the promise is gone, not that the function
                # now breaks it, so a risk is the least a report owes.
                verdict=("COMPATIBLE_WITH_RISK", None)
                if leaving
                else ("COMPATIBLE_WITH_RISK", "COMPATIBLE_WITH_RISK"),
                silent=""
                if leaving
                else "only an optimizing compiler drops the call, and the function "
                "still does what it promised",
                probe="" if leaving else "($(2), 1)",
                edit_classes=("function/attribute_change",),
                fixture=fixture,
                point={"attribute": attribute, "edit": "removed"},
            )
        )
        respelled = with_it.header.replace(
            first,
            "$_PROMISE" if len(spellings) == 1 else spellings[1],
        )
        out.append(
            Step(
                f"{fixture}_respelled",
                "function_contract_attribute",
                with_it,
                Form(
                    (f"#define $_PROMISE {first}\n" if len(spellings) == 1 else "")
                    + respelled,
                    with_it.source,
                ),
                "none",
                "a macro or the double-underscore spelling states the same promise",
                sibling=f"{fixture}_removed",
                verdict=("NO_CHANGE", "COMPATIBLE"),
                edit_classes=("function/attribute_change",),
                fixture=fixture,
                point={"attribute": attribute, "edit": "respelled"},
            )
        )
    # Symbol names behind an asm label.
    redirect = Form(
        "int $(int v);",
        "int $(int v) { return v + 1; }",
        "r = $(2);",
    )
    kept = Form(
        'int $(int v) __asm__("$_v2");\n',
        "int $(int v) { return v + 1; }\n"
        'extern int $_old(int v) __asm__("$");\n'
        '__attribute__((visibility("default"))) int $_old(int v) { return v + 1; }',
    )
    gone = Form('int $(int v) __asm__("$_v2");', "int $(int v) { return v + 2; }")
    labels = Form(
        'int $_a(int v) __asm__("$_one");\nint $_b(int v) __asm__("$_two");',
        "int $_a(int v) { return v + 1; }\nint $_b(int v) { return v + 2; }",
        "r = $_a(1) * 10 + $_b(1);",
    )
    out += [
        Step(
            "c_asm_label_added_symbol_kept",
            "asm_label",
            redirect,
            kept,
            "none",
            "old clients still bind the old symbol; rebuilt ones bind the new one, which does the same",
            sibling="c_asm_label_added_symbol_gone",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            fixture="c_asm_label",
            edit_classes=("function/function_added",),
        ),
        Step(
            "c_asm_label_added_symbol_gone",
            "asm_label",
            redirect,
            gone,
            "binary",
            "the declaration binds another symbol and the old one left the library",
            kinds=("FUNC_REMOVED FUNC_REMOVED_ELF_ONLY FUNC_LIKELY_RENAMED",),
            sibling="c_asm_label_added_symbol_kept",
            fixture="c_asm_label",
            edit_classes=("function/function_renamed",),
        ),
        Step(
            "c_asm_labels_swapped",
            "asm_label",
            labels,
            Form(
                'int $_a(int v) __asm__("$_two");\nint $_b(int v) __asm__("$_one");',
                labels.source,
            ),
            "binary",
            "both symbols stay and trade functions: an old client calls the other one",
            kinds=("SYMBOL_REBOUND",),
            sibling="c_asm_labels_reordered",
            fixture="c_asm_labels",
            edit_classes=("function/function_renamed",),
        ),
        Step(
            "c_asm_labels_reordered",
            "asm_label",
            labels,
            Form(
                "\n".join(reversed(labels.header.split("\n"))),
                labels.source,
            ),
            "none",
            "the declarations trade places and keep their symbols",
            sibling="c_asm_labels_swapped",
            fixture="c_asm_labels",
            edit_classes=("function/declaration_text_only",),
        ),
    ]

    # A calling convention written through a macro inside a pointer type.
    def explicit_cc(macro: str) -> str:
        return (
            "#if defined(_WIN64) && defined(__x86_64__)\n"
            f"#define {macro} __attribute__((sysv_abi))\n"
            "#else\n"
            f"#define {macro} __attribute__((ms_abi))\n"
            "#endif\n"
        )

    cc = explicit_cc("$_CC")

    def callback(prefix: str, attribute: str, params: str, args: str) -> Form:
        attribute = f"{attribute} " if attribute else ""
        return Form(
            f"{prefix}typedef int ({attribute}*$_cb)({params});\nint $($_cb f);",
            f"int $($_cb f) {{ return f({args}); }}",
            "r = $($_hook);",
            "static $_CC int $_hook(int v) { return v + 1; }",
        )

    base = callback(cc, "$_CC", "int", "2")
    for name, new, breaks, why, sibling in (
        (
            "macro_renamed",
            callback(cc + explicit_cc("$_API"), "$_API", "int", "2"),
            "none",
            "another macro expands to the same attribute",
            "convention_dropped",
        ),
        (
            "attribute_spelled_out",
            callback(
                cc,
                "\n#if defined(_WIN64) && defined(__x86_64__)\n"
                "__attribute__((sysv_abi))\n#else\n__attribute__((ms_abi))\n#endif\n",
                "int",
                "2",
            ),
            "none",
            "the attribute the macro expanded to",
            "convention_dropped",
        ),
        (
            "convention_dropped",
            callback(cc, "", "int", "2"),
            "binary",
            "the library passes the argument in another register",
            "macro_renamed",
        ),
        (
            "parameter_added",
            callback(cc, "$_CC", "long, int", "3, 2"),
            "binary",
            "the callback type gains a parameter in front, behind the same macro",
            "macro_renamed",
        ),
    ):
        out.append(
            Step(
                f"c_callback_{name}",
                "convention_through_macro",
                base,
                new,
                breaks,
                why,
                kinds=(
                    "FUNC_PARAMS_CHANGED TYPEDEF_BASE_CHANGED "
                    "CALLING_CONVENTION_CHANGED",
                )
                if breaks != "none"
                else (),
                sibling=f"c_callback_{sibling}",
                host_arch=_X86,
                edit_classes=("function/calling_convention_change",)
                if name == "convention_dropped"
                else ("function/declaration_text_only",)
                if breaks == "none"
                else ("function/param_retyped",),
                fixture="c_callback_convention",
            )
        )
    # const behind a pointer: the call and the object are bit-identical.
    for slot, header, source, client in (
        (
            "variable",
            "extern {Q}char *$;",
            'static char $_text[] = "ab";\n{Q}char *$ = $_text;',
            "char *p = $; r = p[1];",
        ),
        (
            "callback_parameter",
            "typedef int (*$_cb)({Q}int *);\nint $($_cb f);",
            "int $($_cb f) {{ int v = 3; return f(&v); }}",
            "r = $($_hook);",
        ),
        (
            "field",
            "struct $ {{ {Q}char *p; }};\nconst struct $ *$_new(void);",
            'const struct $ *$_new(void) {{ static char t[] = "ab"; '
            "static struct $ v; v.p = t; return &v; }}",
            "char *p = $_new()->p; r = p[1];",
        ),
    ):
        old = Form(
            header.format(Q=""),
            source.format(Q=""),
            client,
            "static int $_hook(int *p) { return *p; }"
            if slot == "callback_parameter"
            else "",
        )
        out.append(
            Step(
                f"c_pointee_const_{slot}",
                "const_behind_pointer",
                old,
                Form(header.format(Q="const "), source.format(Q="const ")),
                "source",
                "same representation and same symbol; only conversions in source change",
                kinds=(
                    "VAR_TYPE_CHANGED FUNC_PARAMS_CHANGED TYPEDEF_BASE_CHANGED "
                    "FIELD_POINTEE_QUALIFIER_CHANGED TYPE_FIELD_TYPE_CHANGED "
                    "PARAM_POINTEE_QUALIFIER_CHANGED PARAM_POINTEE_QUALIFIER_ADDED",
                ),
                sibling=f"c_spell_{'pointer_parameter' if slot != 'field' else 'field'}_stdint",
                constructs=(
                    {
                        "variable": "variable",
                        "field": "struct",
                        "callback_parameter": "function",
                    }[slot],
                ),
                edit_classes=(
                    {
                        "variable": "variable/retyped_same_size",
                        "field": "struct/retype_same_layout",
                        "callback_parameter": "function/param_pointee_cv",
                    }[slot],
                ),
                point={"slot": slot},
            )
        )
    return out


# --- data objects, arrays, alignment, opaque types ---------------------------


def _data_steps() -> list[Step]:
    out: list[Step] = []
    out += pair(
        Step(
            "c_array_bound_stated",
            "incomplete_array",
            Form("extern int $[];", "int $[4] = {1, 2, 3, 4};", "r = $[1];"),
            Form(
                "extern int $[4];",
                "int $[4] = {1, 2, 3, 4};",
                "r = (int)(sizeof($) / sizeof($[0]));",
            ),
            "none",
            "the types are compatible (C17 6.7.6.2p6) and the object is the same",
            sibling="c_array_bound_dropped",
            edit_classes=RESPELLED,
        ),
        "c_array_bound_dropped",
        breaks="source",
        why="sizeof no longer compiles on the incomplete type",
        kinds=("VAR_TYPE_CHANGED",),
    )
    for old, new in (("0", ""), ("", "0")):
        name = "zero_to_flexible" if old else "flexible_to_zero"

        def tail(bound: str, element: str = "char") -> Form:
            return Form(
                f"struct $ {{ int n; {element} d[{bound}]; }};\nconst struct $ *$_new(void);",
                "const struct $ *$_new(void) { static int raw[4]; struct $ *p = "
                "(struct $ *)raw; p->d[1] = 2; return p; }",
                "r = $_new()->d[1];",
            )

        out += [
            Step(
                f"c_tail_array_{name}",
                "flexible_array_respelled",
                tail(old),
                tail(new),
                "none",
                "GNU [0] and C99 [] are the same trailing array: size, offset and "
                "element type are equal",
                sibling=f"c_tail_array_{name}_retyped",
                constructs=("flexible_array",),
                fixture=f"c_tail_array_{name}",
            ),
            Step(
                f"c_tail_array_{name}_retyped",
                "flexible_array_respelled",
                tail(old),
                tail(new, "short"),
                "binary",
                "the elements are wider",
                kinds=("TYPE_FIELD_TYPE_CHANGED STRUCT_FIELD_TYPE_CHANGED",),
                sibling=f"c_tail_array_{name}",
                constructs=("flexible_array",),
                fixture=f"c_tail_array_{name}",
            ),
        ]

    def aligned(attribute: str) -> Form:
        return Form(
            f"typedef struct {{ long a; long b; }} $_t{attribute};\n"
            "unsigned long $_size(void);",
            "struct $_box { char c; $_t v; };\n"
            "unsigned long $_size(void) { return sizeof(struct $_box); }",
            "r = $_size() == sizeof(struct $_mine);",
            "struct $_mine { char c; $_t v; };",
        )

    out += [
        Step(
            "c_alias_alignment_raised",
            "alignment_of_alias",
            aligned(""),
            aligned(" __attribute__((aligned(64)))"),
            "binary",
            "a client record that embeds the alias changes its layout",
            kinds=("TYPE_ALIGNMENT_CHANGED",),
            # No declaration names the alias, so the headers show no record of
            # the library's that a caller shares.
            verdict=("COMPATIBLE_WITH_RISK", "BREAKING"),
            sibling="c_alias_alignment_restated",
            constructs=("typedef",),
            edit_classes=("typedef/retarget_size_change",),
            fixture="c_alias_alignment",
        ),
        Step(
            "c_alias_alignment_restated",
            "alignment_of_alias",
            aligned(""),
            aligned(" __attribute__((aligned(__alignof__(long))))"),
            "none",
            "the attribute states the natural alignment",
            sibling="c_alias_alignment_raised",
            constructs=("typedef",),
            edit_classes=("typedef/retarget_same_size",),
            fixture="c_alias_alignment",
            needs=("natural_layout",),
        ),
    ]
    for kind, decl, init in (
        ("array", "char $[16]", "= {1, 2}"),
        ("pointer", "const char *$", '= "a"'),
        ("record", "struct $_r $", "= {1, 2}"),
    ):
        before = "struct $_r { int a; int b; };\n" if kind == "record" else ""
        attr = " __attribute__((aligned(64)))"
        old = Form(
            f"{before}extern {decl};",
            f"{decl} {init};",
            "r = $_AT;".replace(
                "$_AT",
                {
                    "array": "$[1]",
                    "pointer": "$[0]",
                    "record": "$.b",
                }[kind],
            ),
        )
        out += [
            Step(
                f"c_variable_alignment_{kind}_raised",
                "alignment_of_variable",
                old,
                Form(f"{before}extern {decl}{attr};", f"{decl}{attr} {init};"),
                "binary",
                "an old program that copies the object places it at the old alignment, "
                "and the rebuilt library may rely on the new one",
                kinds=("VAR_ALIGNMENT_CHANGED",),
                sibling=f"c_variable_alignment_{kind}_restated",
                silent="the linker may place the copy on a 64-byte boundary by chance",
                probe="__alignof__($)",
                constructs=("variable",),
                edit_classes=("variable/alignment_change",),
                fixture=f"c_variable_alignment_{kind}",
                point={"object": kind},
            ),
            Step(
                f"c_variable_alignment_{kind}_restated",
                "alignment_of_variable",
                old,
                Form(
                    f"{before}extern {decl};\nextern {decl};",
                    f"{decl} {init};",
                ),
                "none",
                "a repeated declaration of the same object",
                sibling=f"c_variable_alignment_{kind}_raised",
                edit_classes=RESPELLED,
                fixture=f"c_variable_alignment_{kind}",
                point={"object": kind},
            ),
        ]
    opaque = Form(
        "typedef struct $ $_t;\n$_t *$_new(void);\nint $_get(const $_t *p);",
        "struct $ { int held; };\n$_t *$_new(void) { static $_t v = {3}; return &v; }\n"
        "int $_get(const $_t *p) { return p->held; }",
        "r = $_get($_new());",
    )
    body = "typedef struct $ { int held; } $_t;"
    shown = Form(
        opaque.header.replace("typedef struct $ $_t;", body),
        opaque.source.replace("struct $ { int held; };\n", ""),
        "r = $_new()->held;",
    )
    out += pair(
        Step(
            "c_opaque_definition_published",
            "opaque_definition",
            opaque,
            shown,
            "none",
            "no client could depend on the layout before",
            sibling="c_definition_withdrawn",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            edit_classes=("struct/record_defined",),
        ),
        "c_definition_withdrawn",
        breaks="source",
        why="clients that name a member do not compile; old programs keep their layout",
        verdict=("API_BREAK", "BREAKING"),
        kinds=("TYPE_BECAME_OPAQUE",),
        edit_classes=("struct/record_opaque",),
    )
    var = Form("extern int $;", "int $ = 3;", "r = $;")
    out += [
        Step(
            "c_variable_left_header_export_kept",
            "variable_declaration_removed",
            var,
            Form(
                "",
                'extern __attribute__((visibility("default"))) int $;\nint $ = 3;',
            ),
            "source",
            "old programs still find the object; a rebuild does not",
            kinds=("VAR_REMOVED",),
            sibling="c_variable_added_beside",
            constructs=("variable",),
            edit_classes=("variable/export_declaration_mismatch",),
            fixture="c_variable_left",
        ),
        Step(
            "c_variable_became_static",
            "variable_declaration_removed",
            var,
            Form(
                "", "static int $ = 3;\nint $_use(void);\nint $_use(void) { return $; }"
            ),
            "binary",
            "the export is gone",
            kinds=("VAR_REMOVED VAR_REMOVED_ELF_ONLY",),
            sibling="c_variable_added_beside",
            constructs=("variable",),
            edit_classes=("variable/variable_removed",),
            fixture="c_variable_left",
        ),
        Step(
            "c_variable_added_beside",
            "variable_declaration_removed",
            var,
            Form("extern int $;\nextern int $_more;", "int $ = 3;\nint $_more = 4;"),
            "none",
            "a second object",
            sibling="c_variable_left_header_export_kept",
            constructs=("variable",),
            edit_classes=("variable/variable_added",),
            fixture="c_variable_left",
        ),
    ]
    trans = Form(
        "typedef union { int *i; void *v; } $_arg;\nint $($_arg a, $_arg b);",
        "int $($_arg a, $_arg b) { return *a.i + 10 * *b.i; }",
        "int v = 3, w = 4; $_arg a, b; a.i = &v; b.i = &w; r = $(a, b);",
    )
    out += [
        Step(
            "c_union_became_transparent",
            "transparent_union",
            trans,
            Form(
                trans.header.replace(
                    "} $_arg;", "} $_arg __attribute__((transparent_union));"
                ),
                trans.source,
            ),
            "none",
            "the argument is passed like the union's first member, which one pointer "
            "union already is; members and layout stay",
            sibling="c_union_gained_wide_member",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            edit_classes=RESPELLED,
            fixture="c_transparent_union",
        ),
        Step(
            "c_union_gained_wide_member",
            "transparent_union",
            trans,
            Form(trans.header.replace("void *v;", "void *v; long w[4];"), trans.source),
            "binary",
            "the union grows past two registers and moves to memory",
            kinds=(
                "TYPE_SIZE_CHANGED UNION_FIELD_ADDED VALUE_ABI_TRAIT_CHANGED "
                "TYPE_FIELD_ADDED",
            ),
            sibling="c_union_became_transparent",
            edit_classes=("union/union_member_added_grows",),
            fixture="c_transparent_union",
        ),
    ]
    return out


# --- returns -----------------------------------------------------------------


def _return_steps() -> list[Step]:
    out = []
    for name, params, args in (
        ("named", "int v", "1"),
        ("unnamed", "int", "1"),
        ("opaque_pointer", "struct $_h *", "(struct $_h *)0"),
    ):
        before = "struct $_h;\n" if name == "opaque_pointer" else ""
        body = (
            params
            if name == "named"
            else params + ("v" if params.endswith("*") else " v")
        )
        fixture = f"c_status_{name}_parameter"
        old = Form(
            f"{before}void $({params});\nint $_seen(void);",
            f"static int $_n;\nvoid $({body}) {{ (void)v; $_n++; }}\n"
            "int $_seen(void) { return $_n; }",
            f"void (*f)({params}) = $; f({args}); r = $_seen();",
        )
        out += [
            Step(
                f"{fixture}_returned",
                "void_result_became_status",
                old,
                Form(
                    f"{before}int $({params});\nint $_seen(void);",
                    f"static int $_n;\nint $({body}) {{ (void)v; return $_n++; }}\n"
                    "int $_seen(void) { return $_n; }",
                ),
                "source",
                "an ignored register result changes no call; a pointer to the function "
                "changes type. Parameter names are not part of either",
                kinds=("FUNC_RETURN_CHANGED",),
                sibling=f"{fixture}_renamed",
                needs=("x86_64_calls",),
                edit_classes=("function/return_retyped",),
                fixture=fixture,
                point={"parameters": name},
            ),
            Step(
                f"{fixture}_renamed",
                "void_result_became_status",
                old,
                Form(
                    old.header.replace(
                        f"({params})",
                        "(struct $_h *h)"
                        if name == "opaque_pointer"
                        else "(int count)",
                    ),
                    old.source,
                ),
                "none",
                "a parameter's name is not part of the interface",
                sibling=f"{fixture}_returned",
                verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                edit_classes=("function/param_renamed",),
                fixture=fixture,
                point={"parameters": name},
            ),
        ]
    return out


C_COMMON = Seed(
    name="c_common",
    lang="c",
    steps=(
        *record_steps("c"),
        *_slot_steps(),
        *_reserved_steps(),
        *_tag_steps(),
        *_constant_steps(),
        *_function_steps(),
        *_data_steps(),
        *_return_steps(),
        *reach_steps("c"),
        *alias_definition_steps("c"),
        *included_steps("c"),
        *enum_representation_steps(),
        *accessor_steps(),
        *flexible_tail_steps(),
        *callback_member_steps(),
    ),
    prologue=("#include <stddef.h>", "#include <stdint.h>"),
    included={
        "c_rec_included_header": included_accessors("c"),
        **dict.fromkeys(included_fixtures("c"), ""),
        "c_macro_in_included_header": "",
    },
)

#: A new default version beside a retained old one. Its own seed: a version
#: script governs every symbol of the library.
_V1 = (
    "int $(int v);",
    '__attribute__((visibility("default"))) int $_v1(int v) {{ return v + 1; }}\n'
    '__asm__(".symver $_v1,$@{D}V1");',
)


def _versions() -> tuple[Step, ...]:
    old = Form(_V1[0], _V1[1].format(D="@"), "r = $(2);")
    new_impl = (
        '\n__attribute__((visibility("default"))) '
        'double $_v2(double v) {{ return v * 3; }}\n__asm__(".symver $_v2,$@@V2");'
    ).format()
    return (
        Step(
            "c_versions_signature_changed_old_kept",
            "retained_symbol_version",
            old,
            Form("double $(double v);", _V1[1].format(D="") + new_impl),
            "source",
            "old programs stay bound to the retained V1; rebuilt ones get V2",
            kinds=("FUNC_PARAMS_CHANGED FUNC_RETURN_CHANGED",),
            sibling="c_versions_new_default_same_signature",
            edit_classes=("function/version_change",),
            fixture="c_versions",
        ),
        Step(
            "c_versions_signature_changed_old_dropped",
            "retained_symbol_version",
            old,
            Form("double $(double v);", new_impl),
            "binary",
            "the version an old program asks for is gone",
            kinds=("FUNC_PARAMS_CHANGED FUNC_RETURN_CHANGED FUNC_REMOVED",),
            sibling="c_versions_new_default_same_signature",
            edit_classes=("function/version_change",),
            fixture="c_versions",
        ),
        Step(
            "c_versions_new_default_same_signature",
            "retained_symbol_version",
            old,
            Form(
                "int $(int v);",
                _V1[1].format(D="")
                + new_impl.replace("double", "int").replace("v * 3", "1 + v"),
            ),
            "none",
            "both versions keep the declared signature",
            sibling="c_versions_signature_changed_old_dropped",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            edit_classes=("function/version_change",),
            fixture="c_versions",
        ),
    )


C_VERSIONS = Seed(
    name="c_versions",
    lang="c",
    steps=_versions(),
    # Every library of the seed defines both version nodes.
    version_script="V1 { global: cm_*; local: *; };\nV2 { } V1;",
)
