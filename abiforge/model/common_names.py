"""Public aliases given another definition, and slots that move between two aliases.

An alias has a name, a written target and the type the target stands for. Only
the last one is a contract. ``alias_definition_steps`` rewrites the target and
keeps the type; ``same_leaf_alias_steps`` keeps the last component of the name a
slot is written with and moves it to an alias of another type.
"""

from __future__ import annotations

from abiforge.model.common_edits import Form, Step

#: kind -> (definitions the alias may name, spelling -> (declarations, target)).
#: ``{B}`` is a second alias in the same scope.
_C_TARGETS: dict[str, tuple[str, dict[str, str]]] = {
    "record": (
        "struct $_s {{ int a; int b; }};\nstruct $_r {{ int b; int a; }};\n",
        {
            "old": "typedef struct $_s {A};",
            "intermediate": "typedef struct $_s {B};\ntypedef {B} {A};",
            "retargeted": "typedef struct $_r {A};",
        },
    ),
    "integer": (
        "",
        {
            # MinGW64 uses unsigned long long for size_t (LLP64).
            "old": "typedef __SIZE_TYPE__ {A};",
            "intermediate": "typedef __SIZE_TYPE__ {B};\ntypedef {B} {A};",
            "standard_name": "typedef size_t {A};",
            "retargeted": "typedef unsigned char {A};",
        },
    ),
}
_CXX_TARGETS: dict[str, tuple[str, dict[str, str]]] = {
    "record": (
        "struct $_s {{ int a; int b; }};\nstruct $_r {{ int b; int a; }};\n",
        {
            "old": "typedef $_s {A};",
            "intermediate": "typedef $_s {B}; typedef {B} {A};",
            "elaborated": "typedef struct $_s {A};",
            "retargeted": "typedef $_r {A};",
        },
    ),
    "integer": (
        "",
        {
            "old": "using {A} = decltype(sizeof(0));",
            "intermediate": "using {B} = decltype(sizeof(0)); using {A} = {B};",
            "standard_name": "using {A} = std::size_t;",
            "retargeted": "using {A} = unsigned char;",
        },
    ),
}
#: place -> (declarations around ``{D}``, the alias's leaf name, a use of it).
_CXX_PLACES: dict[str, tuple[str, str, str]] = {
    "global": ("{D}", "$_A", "$_A"),
    "namespace": ("namespace $_n {{ {D} }}", "A", "$_n::A"),
    "class": ("struct $_c {{ {D} int k; }};", "A", "$_c::A"),
}
_USES = {
    # kind -> (definition's body, client of alias {A})
    "record": ("return p->b;", "{A} v; v.a = 1; v.b = 2; r = $(&v);"),
    "integer": (
        "return (int)p[1];",
        "{A} v[2]; v[0] = 1; v[1] = 2; r = $(v);",
    ),
}


def alias_definition_steps(lang: str) -> list[Step]:
    """A public alias is defined through another name of the same type."""
    c = lang == "c"
    places = {"global": _CXX_PLACES["global"]} if c else _CXX_PLACES
    out = []
    for kind, (types, spellings) in (_C_TARGETS if c else _CXX_TARGETS).items():
        for place, (around, leaf, use) in places.items():
            body, client = _USES[kind]
            name = f"{'c' if c else 'cxx'}_alias_of_{kind}_in_{place}"

            def form(how: str) -> Form:
                text = spellings[how].format(A=leaf, B=leaf.replace("A", "B"))
                return Form(
                    types.format()
                    + around.format(D=text)
                    + f"\nint $(const {use} *p);",
                    f"int $(const {use} *p) {{ {body} }}",
                    client.format(A=use),
                )

            for how in spellings:
                if how == "old":
                    continue
                kept = how != "retargeted"
                out.append(
                    Step(
                        f"{name}_{how}",
                        "respelled_type",
                        form("old"),
                        form(how),
                        "none" if kept else "binary",
                        "the alias names the same type through another name"
                        if kept
                        else "the alias names another type",
                        kinds=()
                        if kept
                        else (
                            "TYPEDEF_BASE_CHANGED FUNC_PARAMS_CHANGED FUNC_REMOVED "
                            "FUNC_REMOVED_ELF_ONLY",
                        ),
                        sibling=f"{name}_{'retargeted' if kept else 'intermediate'}",
                        constructs=("typedef",),
                        edit_classes=(
                            "typedef/respelled"
                            if kept
                            else "typedef/retarget_size_change",
                        ),
                        fixture=name,
                        needs=("size_t_is_long",)
                        if c and "size_t" in spellings[how]
                        else (),
                        point={"target": kind, "place": place, "definition": how},
                    )
                )
    return out


#: slot -> (header, source, client); ``{T}`` is the alias as written.
_SLOTS: dict[str, tuple[str, str, str]] = {
    "result": ("{T} $();", "{T} $() {{ return 3; }}", "r = (int)$();"),
    "method_result": (
        "struct $ {{ {T} get() const; int k; }};",
        "{T} $::get() const {{ return 3; }}",
        "$ s; r = (int)s.get();",
    ),
    "field": (
        "struct $ {{ {T} v; int last; }};\nvoid $_fill($ *p);",
        "void $_fill($ *p) {{ p->v = 3; p->last = 4; }}",
        "$ s; $_fill(&s); r = (int)s.v * 10 + s.last;",
    ),
    "variable": ("extern {T} $;", "{T} $ = 3;", "r = (int)$;"),
    "pointer_parameter": (
        "int $(const {T} *p);",
        "int $(const {T} *p) {{ return (int)*p; }}",
        "int v = 3; r = $(&v);",
    ),
}
_CHANGED = (
    "FUNC_RETURN_CHANGED TYPE_FIELD_TYPE_CHANGED VAR_TYPE_CHANGED FUNC_PARAMS_CHANGED "
    "FUNC_REMOVED FUNC_REMOVED_ELF_ONLY"
)
_OWNERS = {
    "class": "struct $_A {{ typedef int T; }};\nstruct $_B {{ typedef float T; }};\n"
    "struct $_C {{ typedef int T; }};\n",
    "namespace": "namespace $_A {{ typedef int T; }}\nnamespace $_B {{ typedef float T; }}\n"
    "namespace $_C {{ typedef int T; }}\n",
}


#: The library names every alias on both sides. Otherwise debug info drops the one
#: a slot leaves, which a removed declaration does too.
_ALL_USED = "\nstatic $_A::T $_ua; static $_B::T $_ub; static $_C::T $_uc;" + (
    "\n__attribute__((used)) static int $_all() {{ return (int)($_ua + $_ub + $_uc); }}"
)


def same_leaf_alias_steps() -> list[Step]:
    """A slot written ``A::T`` becomes ``B::T``."""
    out = []
    for owner, scopes in _OWNERS.items():
        for slot, (header, source, client) in _SLOTS.items():
            name = f"cxx_member_alias_of_{owner}_in_{slot}"

            def form(scope: str) -> Form:
                spelled = f"$_{scope}::T"
                return Form(
                    scopes.format() + header.format(T=spelled),
                    (source + _ALL_USED).format(T=spelled),
                    client.format(),
                )

            for how, scope, breaks, why in (
                (
                    "other_type",
                    "B",
                    "binary",
                    "the last component is the same and names float, not int",
                ),
                ("same_type", "C", "none", "both aliases name int"),
            ):
                out.append(
                    Step(
                        f"{name}_{how}",
                        "same_leaf_other_type",
                        form("A"),
                        form(scope),
                        breaks,
                        why,
                        kinds=(_CHANGED,) if breaks != "none" else (),
                        sibling=f"{name}_"
                        + ("same_type" if breaks != "none" else "other_type"),
                        constructs=("typedef",),
                        edit_classes=(
                            "typedef/respelled"
                            if breaks == "none"
                            else "typedef/retarget_same_size",
                        ),
                        fixture=name,
                        point={"owner": owner, "slot": slot, "scope": how},
                    )
                )
    return out
