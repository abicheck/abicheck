"""A small release as data: declarations an edit changes and text is written from.

One edit of an ``api_basis`` fixture is a new text of it, so two of them on one
declaration cannot be made at once. Here a release is its declarations, an edit
is a change of them, and the header and the library are written from what
results. Any two edits therefore compose, in the order of the list they are in,
unless the first removes what the second needs (``Gone``).

``AbiLean.ApiBasis.Pairs`` states the same release and computes what its clients
see. The two are written apart; gcc and clang judge both.
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

#: The records written as classes with members in ``Release.functions``.
CLASSES = ("PcObj", "PcGuard", "PcPure", "PcShape", "PcRound")


class Gone(LookupError):
    """The declaration an edit changes is not in the release."""


@dataclass
class Field:
    name: str
    type: str
    #: What the library writes there; ``0`` for a member it does not touch.
    value: int
    array: str = ""
    bits: int = 0
    access: str = "public"
    const: bool = False
    align: int = 0
    init: str = ""


@dataclass
class Record:
    name: str
    fields: list[Field]
    key: str = "struct"
    #: ``(prefix, name)``: ``("", "PcBase")``, ``("private", ...)``.
    bases: list[tuple[str, str]] = field(default_factory=list)
    packed: bool = False
    align: int = 0
    #: ``~T()`` declared, and defined by the library.
    dtor: bool = False
    #: ``T()`` declared, and defined by the library.
    ctor: bool = False
    #: The public header holds the definition.
    visible: bool = True

    def field(self, name: str) -> Field:
        return _named(self.fields, name)

    def at(self, name: str) -> int:
        return self.fields.index(self.field(name))


@dataclass
class Param:
    name: str
    type: str
    default: str = ""
    #: What the library multiplies it with; ``0`` when it does not read it.
    weight: int = 0


@dataclass
class Function:
    name: str
    params: list[Param]
    value: int = 0
    ret: str = "int"
    #: The class it is a member of, or the namespace it is in.
    scope: str = ""
    const: bool = False
    static: bool = False
    ref: str = ""
    noexcept: bool = False
    #: ``noexcept(false)``, for a destructor.
    throws: bool = False
    access: str = "public"
    virtual: bool = False
    pure: bool = False
    final: bool = False
    override: bool = False
    explicit: bool = False
    constexpr: bool = False
    template: bool = False
    #: ``library``, ``inline`` or ``deleted``.
    where: str = "library"
    #: The name the two sides of a rename share.
    id: str = ""

    def param(self, name: str) -> Param:
        return _named(self.params, name)


@dataclass
class Enum:
    name: str
    items: list[tuple[str, int | None]]
    key: str = "enum"
    under: str = ""


@dataclass
class Object:
    name: str
    type: str
    value: str
    const: bool = False


@dataclass
class Release:
    #: Name -> (parameters or ``None``, replacement).
    macros: dict[str, tuple[str | None, str]]
    enums: dict[str, Enum]
    #: Name -> declaration text.
    typedefs: dict[str, str]
    forwards: list[str]
    records: dict[str, Record]
    functions: list[Function]
    objects: dict[str, Object]
    #: Static members of ``PcObj``: name -> (declaration, definition).
    statics: dict[str, tuple[str, str]]
    #: Member text of ``PcObj`` that is no function: friends, templates, types.
    members: dict[str, str]
    #: Class -> its bases, and classes marked final.
    class_bases: dict[str, list[str]]
    final: set[str]
    #: Templates, using-declarations and aliases, each a text of its own.
    texts: dict[str, str]
    #: Macros the header defines after its declarations.
    late: dict[str, str] = field(default_factory=dict)
    #: The inline namespace a function's scope names.
    inline_namespaces: set[str] = field(default_factory=set)

    def copy(self) -> Release:
        # This hot path deserializes only the bytes it creates in this call.
        data = pickle.dumps(self)
        return pickle.loads(data)  # type: ignore[no-any-return]  # nosec B301

    def function(self, ident: str) -> Function:
        for f in self.functions:
            if (f.id or f.name) == ident:
                return f
        raise Gone(ident)

    def record(self, name: str) -> Record:
        """The record, for an edit of it: none of a definition that is withdrawn."""
        found = _key(self.records, name)
        if not found.visible:
            raise Gone(f"the definition of {name}")
        return found

    def enum(self, name: str) -> Enum:
        return _key(self.enums, name)


class _Named(Protocol):
    name: str


_N = TypeVar("_N", bound=_Named)
_T = TypeVar("_T")


def _named(items: list[_N], name: str) -> _N:
    for item in items:
        if item.name == name:
            return item
    raise Gone(name)


def _key(table: dict[str, _T], name: str) -> _T:
    if name not in table:
        raise Gone(name)
    return table[name]


# --- text --------------------------------------------------------------------


def _member(f: Field) -> str:
    text = f"{'const ' if f.const else ''}{f.type} {f.name}"
    if f.align:
        text = f"alignas({f.align}) {text}"
    if f.array:
        text += f"[{f.array}]"
    if f.bits:
        text += f" : {f.bits}"
    return text + (f" = {f.init}" if f.init else "") + ";"


def _record_head(r: Record) -> str:
    attrs = [
        *(["packed"] if r.packed else []),
        *([f"aligned({r.align})"] if r.align else []),
    ]
    attr = f" __attribute__(({', '.join(attrs)}))" if attrs else ""
    bases = ", ".join(f"{how} {name}".strip() for how, name in r.bases)
    return f"{r.key}{attr} {r.name}" + (f" : {bases}" if bases else "")


def record_text(r: Record) -> str:
    out, access = [], "public"
    for f in r.fields:
        if f.access != access:
            access = f.access
            out.append(f"{access}:")
        out.append(_member(f))
    if r.ctor:
        out.append(f"public: {r.name}();")
    if r.dtor:
        out.append(f"public: ~{r.name}();")
    return f"{_record_head(r)} {{ {' '.join(out)} }};"


def _params(f: Function, defaults: bool) -> str:
    return ", ".join(
        p.type.replace("@", p.name)
        if "@" in p.type
        else f"{p.type} {p.name}"
        + (f" = {p.default}" if defaults and p.default else "")
        for p in f.params
    )


def _is_special(f: Function) -> bool:
    return f.name.lstrip("~") == f.scope


def _body(f: Function) -> str:
    own = " + seed" if f.scope == "PcObj" and not f.static else ""
    read = "".join(f" + {p.weight} * pc_v({p.name})" for p in f.params if p.weight)
    if f.name == f.scope:
        members = {"PcObj": " : seed(1), rate(0)", "PcGuard": " : guard(1), secret(2)"}
        init = members.get(f.scope, "")
        assign = f"seed = {f.value}{read};" if f.scope == "PcObj" else ""
        return f"{init} {{ {assign} }}"
    if f.name.startswith("~"):
        return " { pc_destroyed += 1; }" if f.where == "library" else " {}"
    if f.ret.endswith("&"):
        return f" {{ static int out; out = {f.value}{own}{read}; return out; }}"
    if f.name == "pc_hook":
        read += " + pc_run(h, v)"
    if f.name == "pc_ops":
        read += " + pc_run(t[0].start, 1) + pc_run(t[1].stop, 2)"
    if f.ret == "double" and f.where == "library":
        return f" {{ double out = {f.value}{own}{read}; pc_scratch(); return out; }}"
    return f" {{ return ({f.ret})({f.value}{own}{read}); }}"


def _tail(f: Function) -> str:
    return (
        (" const" if f.const else "")
        + (f" {f.ref}" if f.ref else "")
        + (" noexcept" if f.noexcept else " noexcept(false)" if f.throws else "")
    )


def declaration(f: Function) -> str:
    lead = "".join(
        word + " "
        for word, on in (
            ("explicit", f.explicit),
            ("static", f.static),
            ("virtual", f.virtual and not f.override),
            ("constexpr", f.constexpr),
            (
                "inline",
                f.where == "inline" and f.scope not in CLASSES and not f.constexpr,
            ),
        )
        if on
    )
    ret = "" if _is_special(f) or f.name == f"operator {f.ret}" else f"{f.ret} "
    text = f"{lead}{ret}{f.name}({_params(f, True)}){_tail(f)}"
    text += (" override" if f.override else "") + (" final" if f.final else "")
    if f.template:
        text = "template <class T> " + text
    if f.where == "deleted":
        return text + " = delete;"
    if f.pure:
        return text + " = 0;"
    # A body in the header may name nothing the library keeps to itself.
    return text + (
        _body(f).replace("pc_v(", "pc_read(") if f.where == "inline" else ";"
    )


def definition(f: Function) -> str:
    if f.where != "library" or f.pure:
        return ""
    scope = f"{f.scope}::" if f.scope else ""
    ret = "" if _is_special(f) or f.name == f"operator {f.ret}" else f"{f.ret} "
    return f"{ret}{scope}{f.name}({_params(f, False)}){_tail(f)}{_body(f)}"


def _class(r: Release, name: str) -> str:
    bases = ", ".join(f"public {b}" for b in r.class_bases.get(name, ()))
    out = [
        f"class {name}{' final' if name in r.final else ''}"
        + (f" : {bases}" if bases else "")
        + " { public:"
    ]
    access = "public"
    if name == "PcObj":
        out += [decl for decl, _ in r.statics.values()] + list(r.members.values())
    for f in r.functions:
        if f.scope != name:
            continue
        if f.access != access:
            access = f.access
            out.append(f"{access}:")
        out.append(declaration(f))
    for m in r.records[name].fields if name in r.records else ():
        if m.access != access:
            access = m.access
            out.append(f"{access}:")
        out.append(_member(m))
    return "\n  ".join(out) + "\n};"


def _namespaced(r: Release, f: Function) -> str:
    if not f.scope:
        return declaration(f)
    lead = "inline " if f.scope in r.inline_namespaces else ""
    return f"{lead}namespace {f.scope} {{ {declaration(f)} }}"


def _enum(e: Enum) -> str:
    under = f" : {e.under}" if e.under else ""
    items = ", ".join(n if v is None else f"{n} = {v}" for n, v in e.items)
    return f"{e.key} {e.name}{under} {{ {items} }};"


def header(r: Release) -> str:
    out = []
    for name, (params, body) in r.macros.items():
        out.append(f"#define {name}{'' if params is None else f'({params})'} {body}")
    out += [f"struct {name};" for name in r.forwards]
    out += [_enum(e) for e in r.enums.values()]
    early = [k for k in r.texts if k.startswith("early:")]
    out += [r.texts[k] for k in early]
    done: set[str] = set()
    typedefs = dict(r.typedefs)

    def emit_typedefs() -> None:
        # A typedef follows the record it names.
        for name, text in list(typedefs.items()):
            named = [rec for rec in (*r.records, *CLASSES) if _mentions(text, rec)]
            if all(n in done or not r.records.get(n) for n in named):
                out.append(text)
                del typedefs[name]

    for name, rec in r.records.items():
        if name in CLASSES:
            continue
        emit_typedefs()
        out.append(record_text(rec) if rec.visible else f"struct {name};")
        done.add(name)
    emit_typedefs()
    out += [_LIBRARY_READS]
    if "PcInfo" in r.records:
        out.append("void pc_info_fill(PcInfo *p); int pc_info_sum(const PcInfo *p);")
    late = {f.scope for f in r.functions} & set(CLASSES)
    free = [f for f in r.functions if f.scope not in CLASSES]
    out += [_namespaced(r, f) for f in free if not _needs_class(f)]
    for name in CLASSES:
        if name in late:
            out.append(_class(r, name))
    out += [_namespaced(r, f) for f in free if _needs_class(f)]
    for o in r.objects.values():
        out.append(
            f"extern {'const ' if o.const else ''}{o.type.replace('@', o.name)};"
        )
    out += [t for k, t in r.texts.items() if not k.startswith("early:")]
    out += [f"#define {name} {body}" for name, body in r.late.items()]
    return "\n".join(filter(None, out))


#: Fixed declarations: how the library fills and reads what clients hold.
_LIBRARY_READS = """\
void pc_fill(PcRec *p, int n); int pc_sum(const PcRec *p, int n);
int pc_read(const PcRec &r); int pc_read(const int *p); int pc_read(int *p);
int pc_read(const char *p); int pc_pair_last(); int pc_bits(const PcRec *p);
template <class T> inline int pc_read(T v) { return (int)v; }"""


def _mentions(text: str, name: str) -> bool:
    words = text.replace("*", " ").replace(";", " ").replace("<", " ").split()
    return name in words


def _needs_class(f: Function) -> bool:
    return any(c in t for c in CLASSES for t in (f.ret, *(p.type for p in f.params)))


# --- the library -------------------------------------------------------------


def _touch(r: Release, rec: Record, var: str, write: bool, scale: int) -> list[str]:
    """Statements that write *rec*'s members, or add them to ``t``."""
    out = []

    def one(f: Field, at: str, weight: int) -> str:
        if not write:
            return f"t += (int){at} * {weight};"
        if f.const:
            # A packed member takes no reference, a const one no assignment.
            return f"const_cast<{f.type} &>({at}) = ({f.type}){f.value};"
        return f"{at} = ({f.type}){f.value};"

    for f in rec.fields:
        if not f.value:
            continue
        at = f"{var}.{f.name}"
        weight = scale + f.value
        inner = r.records.get(f.type)
        if inner is not None and inner.key == "union":
            # Each union member of the record uses one alternative of the two.
            if f.value <= len(inner.fields) and inner.fields[f.value - 1].value:
                alternative = inner.fields[f.value - 1]
                out.append(one(alternative, f"{at}.{alternative.name}", weight))
        elif inner is not None:
            out += _touch(r, inner, at, write, weight)
        elif f.array:
            # The library fills what there is and reads what there always was.
            bound = f"sizeof({at}) / sizeof({at}[0])" if write else "4"
            loop = f"for (unsigned i = 0; i < {bound}; ++i)"
            out.append(f"{loop} {one(f, at + '[i]', scale)}")
        elif f.type == "PcHook":
            out.append(f"{at} = 0;" if write else f"t += {at} ? 1000 : 0;")
        elif f.type.startswith("PcBox"):
            out.append(f"{at}.v = {f.value};" if write else f"t += {at}.v * {weight};")
        else:
            out.append(one(f, at, weight))
    for _, base in rec.bases:
        inner = r.records.get(base)
        if inner is not None:
            out += _touch(r, inner, f"(({base} &){var})", write, scale + 1)
    return out


_SOURCE_HEAD = """\
template <class T> static int pc_v(T v) { return (int)v; }
template <class T> static int pc_v(T *p) { return p ? (int)*p : 0; }
static int pc_v(void *p) { return *(int *)p; }
static int pc_v(const void *p) { return *(const int *)p; }
static int pc_v(const PcObj &o) { return o.seed; }
static int pc_v(const PcGuard &o) { return o.guard + o.secret; }
/* Every form the callback type takes, called with what it accepts. */
static int pc_run(int (*h)(int), int v) { return h(v); }
static int pc_run(int (*h)(int, int), int v) { return h(v, v); }
static int pc_run(int (*h)(), int) { return h(); }
static int pc_run(int (*h)(double), int v) { return h(v); }
static int pc_run(double (*h)(int), int v) { return (int)h(v); }
/* Leaves a number where a caller of an int function would look for a result. */
__attribute__((noinline)) static int pc_scratch() { static volatile int v = 12345; return v; }
int pc_read(const int *p) { return *p; }
int pc_read(int *p) { return *p; }
int pc_read(const char *p) { return *p; }
static int pc_destroyed;"""


def source(r: Release) -> str:
    out = [f"#undef {name}" for name in r.late]
    out.append(_SOURCE_HEAD)
    rec = r.records.get("PcRec")
    if rec is not None:
        fill = " ".join(_touch(r, rec, "(*p)", True, 1))
        total = " ".join(_touch(r, rec, "r", False, 1))
        out += [
            f"static int pc_v(const PcRec &r) {{ int t = 0; {total} return t; }}",
            "int pc_read(const PcRec &r) { return pc_v(r); }",
            f"void pc_fill(PcRec *p, int n) {{ for (; n; ++p, --n) {{ {fill} }} }}",
            "int pc_bits(const PcRec *p) { return p->lo * 100 + p->hi; }",
            "int pc_sum(const PcRec *p, int n) "
            "{ int t = 0; for (; n; ++p, --n) t += pc_v(*p); return t; }",
        ]
    for name, info in r.records.items():
        if info.ctor:
            out.append(f"{name}::{name}() {{}}")
        if info.dtor:
            out.append(f"{name}::~{name}() {{ pc_destroyed += 1; }}")
    for name in ("PcInfo",):
        if name in r.records:
            info = r.records[name]
            if not info.visible:
                out.append(record_text(info))
            fill = " ".join(_touch(r, info, "(*p)", True, 1))
            total = " ".join(_touch(r, info, "(*p)", False, 1))
            out += [
                f"void pc_info_fill(PcInfo *p) {{ {fill} }}",
                f"int pc_info_sum(const PcInfo *p) {{ int t = 0; {total} return t; }}",
            ]
    out += [definition(f) for f in r.functions]
    out += [d for _, d in r.statics.values()]
    for o in r.objects.values():
        text = o.type.replace("@", o.name)
        out.append(
            f"extern {'const ' if o.const else ''}{text}; {'const ' if o.const else ''}{text} = {o.value};"
        )
    out.append(
        "int pc_pair_last() { return pc_pair[sizeof pc_pair / sizeof pc_pair[0] - 1]; }"
    )
    return "\n".join(filter(None, out))
