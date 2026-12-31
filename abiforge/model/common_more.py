"""Common edits of an included header, of enum representation and of accessors.

Shared by both languages where the text is the same. ``included_steps`` edits
declarations that a client sees only because the public header includes theirs.
"""

from __future__ import annotations

from abiforge.model.common_edits import RESPELLED, Form, Step

_RETYPES: dict[str, tuple[Form, Form, Form, tuple[str, ...], str, str]] = {
    # slot -> (old, retyped, respelled, kinds, edit class, construct)
    "result": (
        Form("int $(int v);", "int $(int v) { return v + 1; }", "r = (int)$(2);"),
        Form("float $(int v);", "float $(int v) { return v * 1.5f; }"),
        Form("signed int $(int count);", "int $(int v) { return v + 1; }"),
        ("FUNC_RETURN_CHANGED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY",),
        "function/return_retyped",
        "function",
    ),
    "variable": (
        Form("extern int $;", "int $ = 3;", "r = (int)$;"),
        Form("extern float $;", "float $ = 3;"),
        Form("extern signed int $;", "int $ = 3;"),
        ("VAR_TYPE_CHANGED",),
        "variable/retyped_same_size",
        "variable",
    ),
}


def included_fixtures(short: str) -> tuple[str, ...]:
    """The fixtures of ``included_steps``: their text belongs in the inner header."""
    return tuple(f"{short}_included_{slot}" for slot in _RETYPES)


def included_steps(short: str) -> list[Step]:
    """An exported declaration changes in a header the public one includes."""
    out = []
    for slot, (old, new, same, kinds, edit, construct) in _RETYPES.items():
        name = f"{short}_included_{slot}"
        out += [
            Step(
                f"{name}_retyped",
                "declaration_in_included_header",
                old,
                new,
                "binary",
                "a client of the public header sees the inner declaration and binds "
                "the exported symbol",
                kinds=kinds,
                sibling=f"{name}_respelled",
                constructs=(construct,),
                edit_classes=(edit,),
                fixture=name,
                point={"slot": slot},
            ),
            Step(
                f"{name}_respelled",
                "declaration_in_included_header",
                old,
                same,
                "none",
                "`signed int` is `int`; a parameter's name is a source risk at most",
                sibling=f"{name}_retyped",
                verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                edit_classes=RESPELLED
                if construct == "variable"
                else (f"{construct}/declaration_text_only",),
                fixture=name,
                point={"slot": slot},
            ),
        ]
    return out


def enum_representation_steps() -> list[Step]:
    """C: a member declared as an enum or as the integer type that represents it."""

    def held(field: str) -> Form:
        return Form(
            f"enum $_e {{ $_A = 1, $_B = 2 }};\nstruct $ {{ {field}; int last; }};\n"
            "void $_fill(struct $ *p);",
            "void $_fill(struct $ *p) { p->mode = $_B; p->last = 4; }",
            "struct $ v; $_fill(&v); r = (int)v.mode * 10 + v.last;",
        )

    out = []
    for name, old, new in (
        ("unsigned_to_enum", "unsigned mode", "enum $_e mode"),
        ("enum_to_unsigned", "enum $_e mode", "unsigned mode"),
    ):
        out += [
            Step(
                f"c_field_{name}",
                "enum_and_its_integer",
                held(old),
                held(new),
                "none",
                "C 6.7.2.2: an enum is compatible with the integer type that represents "
                "it, here unsigned int",
                needs=("int_enum",),
                sibling=f"c_field_{name}_widened",
                verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
                edit_classes=("struct/retype_same_layout",),
                fixture=f"c_field_{name}",
                point={"from": old},
            ),
            Step(
                f"c_field_{name}_widened",
                "enum_and_its_integer",
                held(old),
                # Wider than the int-sized enum on both LP64 and LLP64.
                held("unsigned long long mode"),
                "binary",
                "the member is wider and the next one moves",
                kinds=("TYPE_FIELD_TYPE_CHANGED TYPE_FIELD_OFFSET_CHANGED",),
                needs=("wide_long",),
                sibling=f"c_field_{name}",
                edit_classes=("struct/retype_grows",),
                fixture=f"c_field_{name}",
                point={"from": old},
            ),
        ]
    return out


def accessor_steps() -> list[Step]:
    """An ``errno``-style move: the name becomes a macro over a function."""
    old = Form("extern int $;", "int $ = 3;", "r = $; $ = 4; r += $;")
    source = (
        '#undef $\n__attribute__((visibility("default"))) int $ = 3;\n'
        "int *$_location(void) { return &$; }"
    )
    return [
        Step(
            "c_variable_became_macro_accessor",
            "variable_declaration_removed",
            old,
            Form("int *$_location(void);\n#define $ (*$_location())", source),
            "none",
            "old programs still find the object; every use of the name compiles and "
            "reads the same object. A client's own `extern int` declaration does not "
            "compile any more",
            sibling="c_variable_became_accessor_unnamed",
            verdict=("NO_CHANGE", "API_BREAK"),
            constructs=("variable",),
            edit_classes=("variable/export_declaration_mismatch",),
            fixture="c_variable_accessor",
        ),
        Step(
            "c_variable_became_accessor_unnamed",
            "variable_declaration_removed",
            old,
            Form("int *$_location(void);", source),
            "source",
            "the accessor is there and the old name is not",
            kinds=("VAR_REMOVED",),
            sibling="c_variable_became_macro_accessor",
            constructs=("variable",),
            edit_classes=("variable/export_declaration_mismatch",),
            fixture="c_variable_accessor",
        ),
    ]


def flexible_tail_steps() -> list[Step]:
    """A trailing member of no size beside a trailing member of some size."""

    def tail(extra: str) -> Form:
        return Form(
            f"struct $ {{ int n; int last; {extra}}};\nvoid $_fill(struct $ *p);\n"
            "unsigned long $_size(void);",
            "void $_fill(struct $ *p) { p->n = 1; p->last = 2; }\n"
            "unsigned long $_size(void) { return sizeof(struct $); }",
            "struct $ v; $_fill(&v); r = v.n * 10 + v.last; "
            "r = r * 2 + ($_size() == sizeof(v));",
        )

    return [
        Step(
            "c_flexible_tail_added",
            "flexible_array_respelled",
            tail(""),
            tail("char d[]; "),
            "none",
            "a flexible array adds no size and moves nothing",
            sibling="c_sized_tail_added",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("flexible_array",),
            fixture="c_tail",
        ),
        Step(
            "c_sized_tail_added",
            "flexible_array_respelled",
            tail(""),
            tail("char d[4]; "),
            "binary",
            "the record grows",
            kinds=("TYPE_SIZE_CHANGED TYPE_FIELD_ADDED",),
            sibling="c_flexible_tail_added",
            constructs=("flexible_array",),
            fixture="c_tail",
        ),
    ]


def callback_member_steps() -> list[Step]:
    """A callback held in a record: the parameter's pointee gains ``const``."""

    def held(param: str) -> Form:
        return Form(
            f"struct $ {{ int (*on)({param} *); int last; }};\n"
            "int $_run(const struct $ *o);",
            f"int $_run(const struct $ *o) {{ {param} v = 3; return o->on(&v); }}",
            "struct $ o; o.on = $_hook; o.last = 0; r = $_run(&o);",
            "static int $_hook(int *p) { return *p; }",
        )

    return [
        Step(
            "c_callback_member_parameter_const",
            "const_behind_pointer",
            held("int"),
            held("const int"),
            "source",
            "the member and the call are the same bits; the client's function no longer "
            "converts",
            kinds=(
                "TYPE_FIELD_TYPE_CHANGED STRUCT_FIELD_TYPE_CHANGED "
                "FIELD_POINTEE_QUALIFIER_CHANGED "
                "PARAM_POINTEE_QUALIFIER_CHANGED PARAM_POINTEE_QUALIFIER_ADDED",
            ),
            sibling="c_callback_member_parameter_renamed",
            edit_classes=("struct/retype_same_layout",),
            fixture="c_callback_member",
            point={"slot": "callback_member"},
        ),
        Step(
            "c_callback_member_parameter_renamed",
            "const_behind_pointer",
            held("int"),
            Form(
                held("int").header.replace("int *)", "int *value)"), held("int").source
            ),
            "none",
            "a parameter's name is no contract",
            sibling="c_callback_member_parameter_const",
            edit_classes=("struct/declaration_text_only",),
            fixture="c_callback_member",
            point={"slot": "callback_member"},
        ),
    ]
