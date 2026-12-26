"""Ways a public declaration reaches an edited record: the report must name it.

A consumer check asks which of the functions and variables a program uses are
affected (``Step.affects``). A finding that omits the one below calls a broken
client safe, however right its kind and verdict are.
"""

from __future__ import annotations

from dataclasses import dataclass

from abiforge.model.common_edits import Form, Step


@dataclass(frozen=True)
class Path:
    """How one declaration reaches the record ``$``."""

    #: Declarations; ``{B}`` is the record's body and ``{P}`` the declaration's name.
    header: str
    #: The definition of the reaching declaration.
    source: str
    #: The declaration's leaf name.
    names: str = "$_use"


_USE = "unsigned long {{P}}({0}p) {{{{ (void)p; return sizeof({1}); }}}}"
_DECL = "unsigned long {{P}}({0}p);"


def _parameter(between: str, param: str, record: str = "struct $") -> Path:
    head = f"{record} {{{{ {{B}} }}}};\n" + (between + "\n" if between else "")
    return Path(head + _DECL.format(param), _USE.format(param, record))


_C_PATHS: dict[str, Path] = {
    "typedef_with_other_tag": _parameter("typedef struct $ $_a;", "$_a *"),
    "enclosing_record": _parameter("struct $_o {{ struct $ in; }};", "struct $_o *"),
    "pointer_member": _parameter("struct $_o {{ struct $ *in; }};", "struct $_o *"),
    "tag": _parameter("", "struct $ *"),
    "exported_variable": Path(
        "struct $ {{ {B} }};\nextern struct $ {P};",
        "struct $ {P};",
        "$_object",
    ),
}
_CXX_PATHS: dict[str, Path] = {
    "base_class": _parameter("struct $_d : $ {{ int own; }};", "const $_d &"),
    "base_of_base": _parameter(
        "struct $_m : $ {{ }};\nstruct $_d : $_m {{ int own; }};", "const $_d &"
    ),
    "using_alias": _parameter("using $_a = $;", "const $_a &"),
    "class_member_alias": _parameter(
        "struct $_k {{ using value = $; }};", "$_k::value &"
    ),
    "template_argument": _parameter(
        "template <class T> struct $_b {{ T v; }};", "const $_b<$> &"
    ),
    "own_method": Path(
        "struct $ {{ {B} unsigned long {P}() const; }};",
        "unsigned long $::{P}() const {{ return sizeof($); }}",
        "$_peek",
    ),
    "exported_variable": Path(
        "struct $ {{ {B} }};\nextern $ {P};", "$ {P};", "$_object"
    ),
}


def reach_steps(lang: str) -> list[Step]:
    """A record grows, or is respelled, behind each path of *lang*."""
    short, void = ("c", "void") if lang == "c" else ("cxx", "")
    out = []
    for via, path in (_C_PATHS if lang == "c" else _CXX_PATHS).items():

        def form(body: str) -> Form:
            names = {"B": body, "P": path.names}
            return Form(
                path.header.format(**names) + f"\nunsigned long $_size({void});",
                path.source.format(**names)
                + f"\nunsigned long $_size({void}) {{ return sizeof(struct $); }}",
                "r = $_size() == sizeof(struct $);",
            )

        name = f"{short}_reach_{via}"
        out += [
            Step(
                f"{name}_grown",
                "affected_functions_named",
                form("int x; int y;"),
                form("int x; int y; int z;"),
                "binary",
                "the declaration uses the grown record, whatever name it reaches it by",
                kinds=("TYPE_SIZE_CHANGED",),
                sibling=f"{name}_respelled",
                affects=path.names,
                edit_classes=("struct/insert_tail_shifts",),
                fixture=name,
                point={"via": via},
            ),
            Step(
                f"{name}_respelled",
                "affected_functions_named",
                form("int x; int y;"),
                form("signed int x; int y;"),
                "none",
                "`signed int` is `int`",
                sibling=f"{name}_grown",
                edit_classes=("struct/declaration_text_only",),
                fixture=name,
                point={"via": via},
            ),
        ]
    return out
