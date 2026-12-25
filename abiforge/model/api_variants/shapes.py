"""Where an operand type stands, how it is spelled, and which scope holds it.

Three of the factors of ``abiforge.model.api_variants``. Each function takes a
type or a declaration and returns the same one in another place; none knows
which edit it is used for.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from abiforge.model.api_variants.types import VType, lang

#: Where the operand stands in the type a declaration is written with.
POSITIONS = ("plain", "pointee", "referent", "template_argument", "callback_parameter")
#: How a client reaches a record: what else is laid out or passed with it.
REACHES = (
    "object",
    "element",
    "member",
    "base",
    "template_argument",
    "parameter",
    "result",
)
SPELLINGS = ("direct", "typedef", "using", "macro", "elaborated", "trailing_result")
CONTEXTS = (
    "global",
    "namespace",
    "inline_namespace",
    "class",
    "class_template",
    "extern_c",
)

_BOX = "template <class V> struct VPack { V item; };"


def _object(t: VType) -> str:
    return f"static {t.declare('v_obj')} = {t.value};"


def _join(*parts: str) -> str:
    return "\n".join(dict.fromkeys(p for p in parts if p))


def lines(*texts: str) -> str:
    """*texts* line by line, each line once."""
    return _join(*(line for text in texts for line in text.split("\n")))


def position_problem(t: VType, position: str, std: str) -> str:
    """The rule by which *t* cannot stand at *position*, or ``""``."""
    if position in ("referent", "template_argument") and lang(std) == "c":
        return "C has neither references nor templates"
    if position == "pointee" and t.category == "reference":
        return "[dcl.ref]/5: there are no pointers to references"
    if position == "referent" and t.category == "reference":
        return "[dcl.ref]/6: a reference to a reference collapses to a reference"
    if position == "template_argument" and t.bind == "&&":
        return "[class.copy.ctor]/10: an rvalue reference member deletes the copy"
    return ""


def at_position(t: VType, position: str) -> VType:
    """The type *position* builds from *t*, as a type of its own."""
    if position in ("plain", "-"):
        return t
    defs = lines(t.defs, _object(t))
    if position == "pointee":
        star = "(*{})" if t.category == "array" else "*{}"
        return replace(
            t,
            decl=t.decl.format(star),
            value="&v_obj",
            holds=t.test("(*{})"),
            defs=defs,
            elaborated="",
            size=8,
            align=8,
            category="pointer",
        )
    if position == "referent":
        ref = "(&{})" if t.category == "array" else "&{}"
        if t.category == "array":
            decl = "const " + t.decl.format(ref)
        else:
            decl = t.decl.format("const " + ref)
        return replace(
            t,
            decl=decl,
            value="v_obj",
            defs=defs,
            elaborated="",
            size=8,
            align=8,
            bind="&",
            category="reference",
        )
    if position == "template_argument":
        return replace(
            t,
            decl=f"VPack<{t.unit}> {{}}",
            value=f"{{{t.value}}}",
            holds=t.test("{}.item"),
            header=lines(t.header, _BOX),
            elaborated="",
            bind="",
            category="template instance",
        )
    if position == "callback_parameter":
        given = "static_cast<int &&>(v_obj)" if t.name == "rref" else "v_obj"
        given = "static_cast<long &&>(v_obj)" if t.name == "rref_long" else given
        takes = f"static int v_hook({t.declare('a')}) {{ return {t.test('a')}; }}"
        return replace(
            t,
            decl=f"int (*{{}})({t.unit})",
            value="v_hook",
            holds=f"({{}}({given}) == 1)",
            defs=lines(defs, takes),
            elaborated="",
            size=8,
            align=8,
            bind="",
            category="pointer to function",
        )
    raise ValueError(position)


def spelling_problem(t: VType, spelling: str, std: str) -> str:
    """The rule by which *t* has no such spelling, or ``""``."""
    if spelling in ("using", "trailing_result") and lang(std) == "c":
        return "C has neither alias-declarations nor trailing result types"
    if spelling == "elaborated" and (not t.elaborated or lang(std) == "c"):
        return (
            "[dcl.type.elab]: only a class or an enum has an elaborated name, "
            "and in C it is the only one"
        )
    if spelling == "macro" and not t.decl.endswith(" {}"):
        return "the declared name stands inside the type, so no macro names it whole"
    return ""


def _named(t: VType, elaborated: bool) -> VType:
    """*t* with or without the key of its class or enum, which C requires."""
    if not t.elaborated:
        return t
    return replace(
        t, decl=t.elaborated if elaborated else t.elaborated.split(" ", 1)[1]
    )


def operand(t: VType, inst_position: str, spelling: str, std: str, alias: str) -> VType:
    """*t* at its position, written as *spelling* says."""
    named = _named(t, elaborated=lang(std) == "c" or spelling == "elaborated")
    return _spelled(at_position(named, inst_position), spelling, alias)


def _spelled(t: VType, spelling: str, alias: str) -> VType:
    if spelling in ("direct", "trailing_result", "elaborated"):
        return t
    if spelling == "typedef":
        extra = f"typedef {t.declare(alias)};"
    elif spelling == "using":
        extra = f"using {alias} = {t.unit};"
    elif spelling == "macro":
        alias = f"V_{alias.upper()}"
        extra = f"#define {alias} {t.unit}"
    else:
        raise ValueError(spelling)
    return replace(t, decl=alias + " {}", header=lines(t.header, extra))


@dataclass(frozen=True)
class Scope:
    """One declaration context: the text around it and the path into it."""

    open: str
    close: str
    #: How the library's definitions name a member of the scope, and clients.
    inner: str
    path: str
    #: Definitions of a namespace member may stand inside the reopened scope.
    reopen: bool

    def wrap(self, text: str) -> str:
        return f"{self.open}{text}\n{self.close}" if self.open else text


_SCOPES = {
    "global": Scope("", "", "", "", True),
    "namespace": Scope("namespace v_api {\n", "}", "v_api::", "v_api::", True),
    "inline_namespace": Scope(
        "namespace v_api { inline namespace v1 {\n",
        "} }",
        "v_api::v1::",
        "v_api::",
        True,
    ),
    "extern_c": Scope('extern "C" {\n', "}", "", "", True),
    "class": Scope("struct VHost {\n", "};", "VHost::", "VHost::", False),
    "class_template": Scope(
        "template <class X> struct VHostOf {\n",
        "};",
        "VHostOf<int>::",
        "VHostOf<int>::",
        False,
    ),
}


def scope(context: str) -> Scope:
    return _SCOPES[context]


def is_c_linkage(context: str, std: str) -> bool:
    return lang(std) == "c" or context == "extern_c"
