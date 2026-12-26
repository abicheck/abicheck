"""Record edits crossed with the ways a client reaches the record.

An edit of a record body has one meaning wherever the body stands. What differs
is the path to it: a tag, a typedef of an unnamed record, a member of an unnamed
union, an array element, a base class, a template argument. Each
:class:`Context` writes that path once; each :class:`BodyEdit` states one edit
once; their product is the family.

The client owns the record, the library fills it, and the client reads two
members through its own idea of the layout, so an edit that moves or retypes a
member prints another number. A record that grows makes the library write past
the client's object; the program shows that without depending on what lies there,
by comparing ``$_size`` with its own ``sizeof``.
"""

from __future__ import annotations

from dataclasses import dataclass

from abiforge.model.common_edits import Form, Step

BASE = "int x; int y;"


@dataclass(frozen=True)
class BodyEdit:
    name: str
    body: str
    breaks: str
    kinds: tuple[str, ...]
    why: str
    sibling: str
    #: The name of the second member after the edit.
    second: str = "y"
    #: Declarations the new body needs before the record.
    before: str = ""
    edit_class: str = "struct/reorder"


# A checker may name the moved member, or the enclosing member whose unnamed
# type is now another one.
_MOVED = "TYPE_FIELD_OFFSET_CHANGED STRUCT_FIELD_OFFSET_CHANGED TYPE_FIELD_TYPE_CHANGED"
_RETYPED = "TYPE_FIELD_TYPE_CHANGED STRUCT_FIELD_TYPE_CHANGED UNION_FIELD_TYPE_CHANGED"

BODY_EDITS: tuple[BodyEdit, ...] = (
    BodyEdit(
        "swapped",
        "int y; int x;",
        "binary",
        (_MOVED,),
        "two members trade places: an old client reads each from the other's slot",
        "respelled",
    ),
    BodyEdit(
        "retyped",
        "int x; float y;",
        "binary",
        (_RETYPED,),
        "a member keeps its size and changes its representation",
        "respelled",
        edit_class="struct/retype_same_layout",
    ),
    BodyEdit(
        "renamed",
        "int x; int z;",
        "source",
        ("FIELD_RENAMED",),
        "the slot and type stay, the old name no longer compiles",
        "respelled",
        second="z",
        edit_class="struct/member_rename",
    ),
    BodyEdit(
        "grown",
        "int x; int y; int added;",
        "binary",
        (
            "TYPE_SIZE_CHANGED TYPE_FIELD_ADDED TYPE_FIELD_ADDED_COMPATIBLE "
            "TYPE_FIELD_OFFSET_CHANGED STRUCT_SIZE_CHANGED",
        ),
        "an old client allocates or steps by the old size",
        "respelled",
        edit_class="struct/insert_tail_shifts",
    ),
    BodyEdit(
        "respelled",
        "signed int x; $_num y;",
        "none",
        (),
        "`signed int` and an alias of `int` name the same type",
        "swapped",
        before="typedef int $_num;",
        edit_class="struct/declaration_text_only",
    ),
)


@dataclass(frozen=True)
class Context:
    """One path from a public declaration to the edited record body."""

    name: str
    #: Declarations; ``{B}`` is the body.
    header: str
    #: The expression naming the edited record inside the filled object.
    path: str
    #: The type ``$_fill`` takes a pointer to.
    root: str
    #: Whether a client can name or allocate the record. A record that only
    #: private members mention changes nothing for a client.
    reached: bool = True
    langs: frozenset[str] = frozenset({"c", "c++"})
    client_decl: str = ""
    #: Set when the construct is not the plain ``struct``.
    construct: str = "struct"
    #: Replaces the default accessors (``fill``, ``size``).
    accessors: Form | None = None


_C = frozenset({"c"})
_CXX = frozenset({"c++"})

CONTEXTS: tuple[Context, ...] = (
    Context("tag", "struct $ {{ {B} }};", "p->", "struct $"),
    Context("typedef_of_unnamed", "typedef struct {{ {B} }} $_t;", "p->", "$_t"),
    Context(
        "typedef_chain",
        "struct $ {{ {B} }};\ntypedef struct $ $_a;\ntypedef $_a $_b;",
        "p->",
        "$_b",
        langs=_C,
    ),
    Context(
        "pointer_typedef",
        "typedef struct {{ {B} }} *$_h;",
        "p->",
        "",
        langs=_C,
        accessors=Form(
            "void $_fill($_h p);\nunsigned long $_size(void);",
            "void $_fill($_h p) {{ p->x = 1; p->{Y} = 2; }}\n"
            "unsigned long $_size(void) {{ return sizeof(*($_h)0); }}",
            "__typeof__(*($_h)0) v; $_h p = &v; $_fill(p); r = p->x * 10 + p->y; "
            "r = r * 2 + ($_size() == sizeof(*p));",
        ),
    ),
    Context(
        "unnamed_in_unnamed_union",
        "struct $ {{ int type; union {{ struct {{ {B} }} motion; "
        "struct {{ int code; }} key; }}; }};",
        "p->motion.",
        "struct $",
        construct="union",
    ),
    Context(
        "unnamed_in_named_union",
        "struct $ {{ int k; union {{ struct {{ {B} }} a; int b; }} u; }};",
        "p->u.a.",
        "struct $",
        langs=_C,
        construct="union",
    ),
    Context(
        "unnamed_in_struct",
        "struct $ {{ int id; struct {{ {B} }} at; int last; }};",
        "p->at.",
        "struct $",
        langs=_C,
    ),
    Context(
        "members_of_unnamed_struct",
        "struct $ {{ int id; struct {{ {B} }}; int last; }};",
        "p->",
        "struct $",
    ),
    Context(
        "unnamed_array_element",
        "struct $ {{ int n; struct {{ {B} }} entries[2]; }};",
        "p->entries[1].",
        "struct $",
    ),
    Context(
        "unnamed_behind_pointer",
        "struct $ {{ int n; struct {{ {B} }} *entries; }};",
        "p->entries->",
        "struct $",
        accessors=Form(
            "void $_fill(struct $ *p);\nunsigned long $_size(void);",
            "void $_fill(struct $ *p) {{ p->entries->x = 1; p->entries->{Y} = 2; }}\n"
            "unsigned long $_size(void) {{ return sizeof(*((struct $ *)0)->entries); }}",
            "__typeof__(*((struct $ *)0)->entries) e; struct $ v = {{1, &e}}; "
            "struct $ *p = &v; $_fill(p); r = p->entries->x * 10 + p->entries->y; "
            "r = r * 2 + ($_size() == sizeof(*p->entries));",
        ),
    ),
    Context(
        "unnamed_flexible_array",
        "struct $ {{ int n; struct {{ {B} }} entries[]; }};",
        "p->entries[1].",
        "struct $",
        langs=_C,
        construct="flexible_array",
        accessors=Form(
            "void $_fill(struct $ *p);\nunsigned long $_size(void);",
            "void $_fill(struct $ *p) "
            "{{ p->entries[1].x = 1; p->entries[1].{Y} = 2; }}\n"
            "unsigned long $_size(void) "
            "{{ return sizeof(((struct $ *)0)->entries[0]); }}",
            "static int raw[16]; struct $ *p = (struct $ *)raw; $_fill(p); "
            "r = p->entries[1].x * 10 + p->entries[1].y; "
            "r = r * 2 + ($_size() == sizeof(p->entries[0]));",
        ),
    ),
    Context(
        "nested_by_value",
        "struct $_in {{ {B} }};\nstruct $ {{ int id; struct $_in at; }};",
        "p->at.",
        "struct $",
        langs=_C,
    ),
    Context(
        "variable",
        "struct $ {{ {B} }};\nextern struct $ $_v;",
        "p->",
        "struct $",
        accessors=Form(
            "unsigned long $_size(void);",
            "struct $ $_v = {{ {INIT} }};\n"
            "unsigned long $_size(void) {{ return sizeof(struct $); }}",
            "r = $_v.x * 10 + $_v.y; r = r * 2 + ($_size() == sizeof($_v));",
        ),
    ),
    Context(
        "callback_parameter",
        "struct $ {{ {B} }};\ntypedef int (*$_cb)(struct $);",
        "p->",
        "struct $",
        langs=_C,
        accessors=Form(
            "int $_run($_cb f);\nunsigned long $_size(void);",
            "int $_run($_cb f) {{ struct $ v; v.x = 1; v.{Y} = 2; return f(v); }}\n"
            "unsigned long $_size(void) {{ return sizeof(struct $); }}",
            "r = $_run($_read); r = r * 2 + ($_size() == sizeof(struct $));",
            "static int $_read(struct $ v) {{ return v.x * 10 + v.y; }}",
        ),
    ),
    Context(
        "members_from_macro",
        "#define $_MEMBERS {B}\nstruct $ {{ $_MEMBERS }};",
        "p->",
        "struct $",
        langs=_C,
    ),
    Context(
        "included_header",
        "struct $ {{ {B} }};",
        "p->",
        "struct $",
        # The public header declares the functions (``included_accessors``).
        accessors=Form(
            "",
            "void $_fill(struct $ *p) {{ p->x = 1; p->{Y} = 2; }}\n"
            "unsigned long $_size(void) {{ return sizeof(struct $); }}",
            "struct $ v; $_fill(&v); r = v.x * 10 + (int)v.y; "
            "r = r * 2 + ($_size() == sizeof(struct $));",
        ),
    ),
    # -- C++ paths
    Context(
        "namespace_alias",
        "namespace $_ns {{ struct L {{ {B} }}; using LA = L; }}",
        "p->",
        "$_ns::LA",
        langs=_CXX,
    ),
    Context(
        "class_member_typedef",
        "struct $_impl {{ {B} }};\nclass $_c {{ public: typedef $_impl value; }};",
        "p->",
        "$_c::value",
        langs=_CXX,
    ),
    Context(
        "nested_class",
        "class $_c {{ public: struct In {{ {B} }} in; int last; }};",
        "p->in.",
        "$_c",
        langs=_CXX,
    ),
    Context(
        "base_class",
        "struct $_b {{ {B} }};\nstruct $ : $_b {{ int own; }};",
        "p->",
        "$",
        langs=_CXX,
        construct="inheritance",
    ),
    Context(
        "template_argument",
        "struct $_l {{ {B} }};\ntemplate <class T> struct $_box {{ T v; int last; }};",
        "p->v.",
        "$_box<$_l>",
        langs=_CXX,
        construct="template",
    ),
    Context(
        "header_only_template",
        "template <class T> struct $_tp {{ {B} T t; }};\n",
        "p->",
        "$_tp<int>",
        langs=_CXX,
        construct="template",
    ),
    Context(
        "private_nested",
        "class $ {{ struct Impl {{ {B} }}; Impl *p_; public: $(); int get() const; }};",
        "",
        "",
        reached=False,
        langs=_CXX,
        accessors=Form(
            "unsigned long $_size(void);",
            "$::$() {{ static Impl v; v.x = 1; v.{Y} = 2; p_ = &v; }}\n"
            "int $::get() const {{ return p_->x * 10 + (int)p_->{Y}; }}\n"
            "unsigned long $_size(void) {{ return sizeof($); }}",
            "$ v; r = v.get(); r = r * 2 + ($_size() == sizeof($));",
        ),
    ),
    Context(
        "opaque_pointer",
        "struct $;",
        "",
        "",
        reached=False,
        langs=_C,
        accessors=Form(
            "struct $ *$_new(void);\nint $_get(const struct $ *p);",
            "struct $ {{ {B} }};\n"
            "struct $ *$_new(void) {{ static struct $ v; v.x = 1; v.{Y} = 2; return &v; }}\n"
            "int $_get(const struct $ *p) {{ return p->x * 10 + (int)p->{Y}; }}",
            "r = $_get($_new());",
        ),
    ),
)

_DEFAULT = Form(
    "void $_fill({ROOT} *p);\nunsigned long $_size(void);",
    "void $_fill({ROOT} *p) {{ {PATH}x = 1; {PATH}{Y} = 2; }}\n"
    "unsigned long $_size(void) {{ return sizeof({ROOT}); }}",
    "{ROOT} v; {ROOT} *p = &v; $_fill(p); r = {PATH}x * 10 + (int){PATH}y; "
    "r = r * 2 + ($_size() == sizeof({ROOT}));",
)


def render(context: Context, body: str, second: str = "y", before: str = "") -> Form:
    """The declaration group of *context* around *body*."""
    acc = context.accessors or _DEFAULT
    init = "2, 1" if body.startswith("int y") else "1, 2"
    names = {
        "B": body,
        "Y": second,
        "ROOT": context.root,
        "PATH": context.path,
        "INIT": init,
    }
    header = context.header.format(**names)
    # The definition sits in the source file for an opaque type, and so does
    # the alias its body uses.
    in_header = "{B}" in context.header
    source = acc.source.format(**names)
    return Form(
        "\n".join(filter(None, (before if in_header else "", header)))
        + "\n"
        + acc.header.format(**names),
        source if in_header or not before else f"{before}\n{source}",
        acc.client.format(**names),
        acc.client_decl.format(**names),
    )


#: What the edit is to a construct other than the plain record.
_EDIT_CLASS: dict[str, tuple[str, ...]] = {
    "inheritance": ("inheritance/base_layout_changed",),
    "template": ("template/definition_changed",),
}


def _edit_classes(construct: str, edit: BodyEdit) -> tuple[str, ...]:
    if construct == "struct":
        return (edit.edit_class,)
    if construct == "union":
        # The record is a member of the union: its size carries over.
        resized = edit.edit_class == "struct/insert_tail_shifts"
        how = "resized" if resized else "retyped_same_size"
        return (f"union/union_member_{how}",)
    return _EDIT_CLASS.get(construct, ())


def included_accessors(short: str) -> str:
    """What the public header declares about the record it includes."""
    return ("void $_fill(struct $ *p);\nunsigned long $_size(void);").replace(
        "$", f"cm_{short}_rec_included_header"
    )


def record_steps(lang: str) -> tuple[Step, ...]:
    """Every body edit in every context of *lang*."""
    short = "c" if lang == "c" else "cxx"
    out = []
    for context in CONTEXTS:
        if lang not in context.langs:
            continue
        old = render(context, BASE)
        tag = f"{short}_rec_{context.name}"
        for edit in BODY_EDITS:
            reached = context.reached
            breaks = edit.breaks if reached else "none"
            # An edit no client can see sits beside the same edit of a record
            # every client can name.
            visible = edit.name if edit.breaks != "none" else edit.sibling
            sibling = (
                f"{tag}_{edit.sibling}" if reached else f"{short}_rec_tag_{visible}"
            )
            out.append(
                Step(
                    f"{tag}_{edit.name}",
                    "record_edit_in_context",
                    old,
                    render(context, edit.body, edit.second, edit.before),
                    breaks,
                    edit.why
                    if reached
                    else "no client can name, allocate or read the record: "
                    + edit.why.split(":")[0],
                    kinds=edit.kinds if reached else (),
                    sibling=sibling,
                    constructs=(context.construct,),
                    edit_classes=_edit_classes(context.construct, edit),
                    fixture=tag,
                    # The macro that holds the body has other text, which a
                    # client may use in a way of its own.
                    verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK")
                    if breaks == "none" and context.name == "members_from_macro"
                    else None,
                    point={"edit": edit.name, "context": context.name},
                )
            )
    return tuple(out)
