"""Records and unions with an operand member: the edits of a member list.

A record is declared in its context, reached at one of ``shapes.REACHES`` and
filled in by the library. The client reads every member it knows in both
objects of an array, copies one and hands it back.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from abiforge.model.api_variants.core import Instance, Pair, includes, number, total
from abiforge.model.api_variants.shapes import lines, operand, scope
from abiforge.model.api_variants.types import VType, valued_as


@dataclass(frozen=True)
class Field:
    name: str
    type: VType
    #: An alignment before the declaration.
    before: str = ""
    #: The value's name across a rename.
    means: str = ""
    #: The test of one element, when the member is an array the edit resizes.
    element: str = ""

    @property
    def role(self) -> str:
        return self.means or self.name

    def text(self) -> str:
        return f"{self.before}{self.type.declare(self.name)};"


@dataclass(frozen=True)
class Body:
    fields: tuple[Field, ...]
    key: str = "struct"
    #: Between the key and the name.
    attrs: str = ""
    #: A comment behind the members.
    more: str = ""
    visible: bool = True

    @property
    def roles(self) -> dict[str, Field]:
        return {f.role: f for f in self.fields}


def fields(*fs: Field) -> Body:
    return Body(tuple(fs))


A, B = (Field(n, number(n, v)) for n, v in (("a", 71), ("b", 72)))
_TAIL = number("tail", 79)

#: Per reach: the type the library hands out, its definition, the way to the
#: record in it.
_REACHED = {
    "object": ("{q}", "", ""),
    "element": ("VRow", "struct VRow {{ {q} item[2]; int tail; }};", ".item[1]"),
    "member": ("VOuter", "struct VOuter {{ {q} item; int tail; }};", ".item"),
    "base": (
        "VDerived",
        "struct VDerived : {q} {{ VDerived({q} &&s, int t) : "
        "{q}(static_cast<{q} &&>(s)), tail(t) {{}} int tail; }};",
        "",
    ),
    "template_argument": (
        "VSlot<{q}>",
        "template <class V> struct VSlot {{ V item; int tail; }};",
        ".item",
    ),
}
_BY_VALUE = ("parameter", "result")


@dataclass(frozen=True)
class _Reach:
    """How the two programs name the record *name* and what holds it."""

    inst: Instance
    name: str
    guarded: bool = False

    @property
    def by_value(self) -> bool:
        return self.inst.position in _BY_VALUE

    @property
    def tailed(self) -> bool:
        return self.inst.position not in ("object", *_BY_VALUE)

    @property
    def _row(self) -> tuple[str, str, str]:
        return _REACHED["object" if self.by_value else self.inst.position]

    @property
    def at(self) -> str:
        return self._row[2]

    def record(self, key: str, client: bool) -> str:
        """The record's name; C puts the key before it."""
        space = self.inst.scope
        path = space.path if client or not space.reopen else ""
        return (f"{key} " if self.inst.is_c else "") + path + self.name

    def box(self, key: str, client: bool) -> str:
        text = self._row[0].format(q=self.record(key, client))
        if not self.tailed:
            return text
        if self.inst.is_c:
            return "struct " + text
        return (self.space(client)) + text

    def space(self, client: bool) -> str:
        """The path of what stands beside the record."""
        return self.inst.scope.path if client and self.inst.scope.reopen else ""

    def outer(self, key: str) -> str:
        return self._row[1].format(q=self.record(key, client=False))


def _tests(body: Body, reads: Sequence[str], at: str) -> list[str]:
    return [body.roles[r].type.test(f"{at}{body.roles[r].name}") for r in reads]


def _init(body: Body, reads: Sequence[str]) -> str:
    if body.key == "union":
        active = body.roles[reads[0]]
        return f"{{.{active.name} = {active.type.value}}}"
    return "{" + ", ".join(f.type.value for f in body.fields) + "}"


def record_pair(
    inst: Instance,
    old: Body,
    new: Body,
    *,
    reads: Sequence[str] = (),
    refilled: str = "",
    also: str = "",
    guarded: bool = False,
) -> Pair:
    """The library pair that changes *old* into *new*. Both programs look at
    the members *reads*, by default every one of the old record; the client
    writes each element of the array member *refilled* itself. With *guarded*
    it also checks two integers following a by-value parameter."""
    reach = _Reach(inst, "VRec", guarded)
    reads = reads or list(old.roles)
    movable = all(f.type.bind != "&&" for f in (*old.fields, *new.fields))
    support = includes(
        lines(*(f.type.header for f in (*old.fields, *new.fields))), inst.std
    )
    defs = [lines(*(f.type.defs for f in body.fields)) for body in (old, new)]
    sides = [_library(inst, reach, body, reads, movable) for body in (old, new)]
    return Pair(
        (f"{support}\n{sides[0][0]}", f"{support}\n{sides[1][0]}"),
        (f"{defs[0]}\n{sides[0][1]}", f"{defs[1]}\n{sides[1][1]}"),
        _client(inst, reach, old, reads, movable, refilled) + also,
        "#include <string.h>\n" + defs[0],
    )


def _library(
    inst: Instance, reach: _Reach, body: Body, wanted: Sequence[str], movable: bool
) -> tuple[str, str]:
    """``(header, source)`` of one release."""
    reads = [r for r in wanted if r in body.roles]
    q, box = reach.record(body.key, False), reach.box(body.key, False)
    head = f"{body.key} {body.attrs} VRec".replace("  ", " ")
    members = " ".join(f.text() for f in body.fields)
    definition = f"{head} {{ {members}{body.more} }};"
    functions = [f"{box} *v_items(void);"]
    init = _init(body, reads or list(body.roles))
    item = {
        "base": f"{box}({q}{init}, 79)",
        "element": f"{{{{{init}, {init}}}, 79}}",
        "member": f"{{{init}, 79}}",
        "template_argument": f"{{{init}, 79}}",
    }.get(inst.position, init)
    code = [
        f"static {box} v_store[2] = {{{item}, {item}}};",
        f"{box} *v_items(void) {{ return v_store; }}",
    ]
    if movable:
        tests = _tests(body, reads, f"p{reach.at}.".replace("p.", "p->", 1))
        if reach.tailed:
            tests.append(_TAIL.test("p->tail"))
        functions.append(f"int v_sum(const {box} *p, int n);")
        code.append(
            f"int v_sum(const {box} *p, int n) {{ int r = 0; "
            f"for (; n; ++p, --n) r += {total(tests)}; return r; }}"
        )
    if inst.position == "parameter":
        extra = ", int x, int y" if reach.guarded else ""
        guard = "if (x != 17 || y != 29) return 0; " if reach.guarded else ""
        sig = f"int v_take({q} s{extra})"
        functions.append(sig + ";")
        code.append(f"{sig} {{ {guard}return {total(_tests(body, reads, 's.'))}; }}")
    if inst.position == "result":
        functions.append(f"{q} v_make(void);")
        code.append(f"{q} v_make(void) {{ return v_store[0]; }}")
    shown = definition if body.visible else f"{body.key} VRec;"
    if inst.position == "object" and not inst.edit.endswith("_opaque"):
        # A type of the header that holds the record by value: without one it
        # is a handle the library alone allocates, whose size is its own affair.
        functions.insert(0, f"struct VKeep {{ {q} kept; }};")
    outer = reach.outer(body.key) if reach.tailed else ""
    space = inst.scope
    if space.reopen:
        private = "" if body.visible else definition
        if inst.context == "extern_c" and inst.position == "template_argument":
            # [temp.pre]/6: a template cannot have C linkage.
            header = f"{outer}\n" + space.wrap("\n".join((shown, *functions)))
        else:
            header = space.wrap("\n".join((shown, outer, *functions)))
        return header, space.wrap("\n".join((private, *code)))
    if not body.visible:
        outside = definition.replace(" VRec", f" {space.path}VRec", 1)
        if inst.context == "class_template":
            outside = "template <class X> " + outside.replace("<int>", "<X>", 1)
        code.insert(0, outside)
    return "\n".join((space.wrap(shown), outer, *functions)), "\n".join(code)


def _read_all(body: Body, reads: Sequence[str], at: str, weight: int) -> str:
    """Statements that add one bit for each member. The client copies the
    operand into a variable of the type it knows."""
    out = []
    for k, (role, test) in enumerate(zip(reads, _tests(body, reads, at))):
        f = body.roles[role]
        if role == "m" and f.type.category != "repeated":
            copied = copy_of(f.type, f"{at}{f.name}", "x")
            out.append(f"{{ {copied} r += {weight << k} * {f.type.test('x')}; }}")
        elif role == "m":
            # Every element the header declares, however many that is.
            item = f"{at}{f.name}"
            element = f.element.replace("{}", f"{item}[i]")
            out.append(
                f"{{ int all = 1; for (unsigned i = 0; i < sizeof({item}) / "
                f"sizeof({item}[0]); ++i) all &= {element}; r += {weight << k} * all; }}"
            )
        else:
            out.append(f"r += {weight << k} * {test};")
    return " ".join(out)


def copy_of(t: VType, expr: str, name: str) -> str:
    """A variable *name* of type *t* made from *expr*."""
    if t.category == "array":
        # Assignments: list initialization would refuse a narrowing conversion.
        return f"{t.declare(name)}; {name}[0] = {expr}[0]; {name}[1] = {expr}[1];"
    if t.bind == "&&":
        expr = f"static_cast<{t.unit}>({expr})"
    return f"{t.declare(name)} = {expr};"


def _client(
    inst: Instance,
    reach: _Reach,
    old: Body,
    reads: Sequence[str],
    movable: bool,
    refilled: str,
) -> str:
    """Reads both objects the library made and hands one of its own back."""
    box, ns = reach.box(old.key, True), reach.space(True)
    out = [f"{box} *p = {ns}v_items();"]
    for k in range(2):
        out.append(_read_all(old, reads, f"p[{k}]{reach.at}.", 1 << (4 * k)))
        if reach.tailed:
            out.append(f"r += {8 << (4 * k)} * {_TAIL.test(f'p[{k}].tail')};")
    if refilled:
        # Every element the header declares, in memory that holds zeros.
        item = f"o->{refilled}" if not reach.at else f"o->{reach.at[1:]}.{refilled}"
        each = f"sizeof({item}) / sizeof({item}[0])"
        source = f"p[0]{reach.at}.{refilled}[0]"
        out.append(
            f"static char raw[sizeof({box})] __attribute__((aligned(64))); "
            f"{box} *o = ({box} *)raw; memcpy(raw, p, sizeof raw); "
            f"memset((void *)&{item}, 0, sizeof raw - ((char *)&{item} - raw)); "
            f"for (unsigned i = 0; i < {each}; ++i) "
            f"memcpy((void *)&{item}[i], (void *)&{source}, sizeof {source}); "
            f"r += 1000 * {ns}v_sum(o, 1);"
        )
    elif movable:
        out.append(f"{box} mine = p[0]; r += 1000 * {ns}v_sum(&mine, 1);")
    if inst.position == "parameter":
        extra = ", 17, 29" if reach.guarded else ""
        out.append(f"r += 100000 * {ns}v_take(p[0]{extra});")
    if inst.position == "result":
        out.append(f"{reach.record(old.key, True)} made = {ns}v_make();")
        out.append(_read_all(old, reads, "made.", 1 << 20))
    return " ".join(out)


# --- the edits ---------------------------------------------------------------


def _roomy(t: VType) -> tuple[Field, Field, Field]:
    """Neighbours whose padding holds *t*: ``(first, middle, last)``."""
    need = max(t.size, t.align)
    spelled, size, before, header = "long {}", 8, "", ""
    if 4 < need <= 8:
        spelled, size = "long double {}", 16
    elif need > 8:
        size, before = 64, "V_ALIGNED(64) "
        header = _ALIGNED
    wide = VType("w", spelled, "71", "({} == 71)", header, size=size, align=size)
    tag = VType("b", "char {}", "72", "({} == 72)", size=1, align=1)
    return Field("a", wide, before), Field("b", tag), Field("c", wide, before)


_ALIGNED = "#define V_ALIGNED(n) __attribute__((aligned(n)))"


def _repeated(t: VType, count: int) -> VType:
    """An array of *count* of *t*, every element holding the value."""
    tests = " && ".join(t.holds.replace("{}", f"{{}}[{k}]") for k in range(count))
    return replace(
        t,
        decl=t.decl.format(f"{{}}[{count}]"),
        value="{" + ", ".join([t.value] * count) + "}",
        holds=f"({tests})",
        category="repeated",
    )


def _arrays(edit: str, t: VType) -> tuple[Body, Body]:
    """Two elements more or fewer; the member behind moves, or its alignment
    absorbs one."""
    if edit.endswith("_shifts"):
        old, new = (2, 6) if "grow" in edit else (6, 2)
        follow = B
    else:
        old, new = (3, 4) if "grow" in edit else (4, 3)
        wide = 8
        while wide < 4 * t.size:
            wide *= 2
        kind = replace(number("b", 72), header=_ALIGNED, align=wide)
        follow = Field("b", kind, before=f"V_ALIGNED({wide}) ")
    return (
        fields(Field("m", _repeated(t, old), element=t.holds), follow),
        fields(Field("m", _repeated(t, new), element=t.holds), follow),
    )


def _member_lists(edit: str, m: Field, bare: VType) -> tuple[Body, Body] | None:
    """The insertions; a removal is the insertion backwards."""
    first, middle, last = _roomy(bare)
    pairs = {
        "head_shifts": (fields(A, B), fields(m, A, B)),
        "middle_shifts": (fields(A, B), fields(A, m, B)),
        "tail_shifts": (fields(A, B), fields(A, B, m)),
        "middle_absorbed": (fields(middle, last), fields(middle, m, last)),
        "tail_absorbed": (fields(first, middle), fields(first, middle, m)),
    }
    action, _, where = edit.partition("_")
    if where not in pairs or action not in ("insert", "remove"):
        return None
    return pairs[where] if action == "insert" else (pairs[where][1], pairs[where][0])


def _modified(inst: Instance, m: Field) -> tuple[Body, Body]:
    edit, t = inst.edit, m.type
    old = fields(A, m, B)
    small = Field("s", VType("s", "char {}", "74", "({} == 74)", size=1, align=1))
    if edit.startswith("retype_") and edit != "retype_align_only":
        target = valued_as(inst.new_operand, inst.operand)
        u = operand(target, "plain", inst.spelling, inst.std, "VOther_")
        return old, fields(A, Field("m", u), B)
    if edit == "retype_align_only":
        wide = Field("m", t, f"V_ALIGNED({2 * inst.operand.align}) ")
        plain = Field("m", replace(t, header=lines(t.header, _ALIGNED)))
        return fields(small, plain), fields(small, wide)
    if edit == "packing_change":
        old = fields(small, m, B)
        return old, replace(old, attrs="__attribute__((packed))")
    new = {
        "member_rename": fields(A, Field("k", t, means="m"), B),
        "reorder": fields(m, A, B),
        "member_cv_change": fields(A, Field("m", const(t)), B),
        "record_opaque": replace(old, visible=False),
        "record_kind_change": replace(old, key="union"),
        "record_align_change": replace(old, attrs="__attribute__((aligned(64)))"),
        "declaration_text_only": replace(old, more=" /* the operand is m */"),
    }
    return old, new[edit]


def const(t: VType) -> VType:
    if t.category == "array":
        return replace(t, decl="const " + t.decl)
    return replace(t, decl=t.decl.format("const {}"))


def _bits(edit: str, m: Field) -> tuple[Body, Body]:
    """After the operand, compare two aligned 32-bit allocation units.

    Both releases use the same three values. The last member stays in
    the second unit even when the middle member fits in the first.
    """

    def part(name: str, width: int, value: int, barrier: bool) -> Field:
        suffix = f" : {width}" if width else ""
        t = replace(number(name, value), decl="unsigned {}" + suffix)
        return Field(name, t, before="unsigned : 0; " if barrier else "")

    def layout(width: int, fence: str = "") -> Body:
        return fields(
            m,
            part("a", width, 1, True),
            part("b", 16, 65535, fence == "b"),
            part("c", 16, 3, fence == "c"),
        )

    return {
        "field_to_bitfield": (layout(0), layout(8)),
        "bitfield_to_field": (layout(8), layout(0)),
        "bitfield_width_absorbed": (layout(8), layout(12)),
        "bitfield_width_shifts": (layout(16), layout(17)),
        "bitfield_barrier_shifts": (layout(7), layout(7, "b")),
        "bitfield_barrier_absorbed": (layout(16, "c"), layout(16)),
    }[edit]


def struct_pair(inst: Instance) -> Pair:
    m = Field("m", operand(inst.operand, "plain", inst.spelling, inst.std, "VAlias"))
    if inst.edit in BIT_EDITS:
        return record_pair(inst, *_bits(inst.edit, m))
    if inst.edit in ("record_added", "record_removed"):
        return _whole(inst, fields(A, m, B), inst.edit == "record_added")
    if inst.edit in _ARRAYS:
        old, new = _arrays(inst.edit, m.type)
        return record_pair(inst, old, new, refilled="m")
    old, new = _member_lists(inst.edit, m, inst.operand) or _modified(inst, m)
    if inst.edit == "member_cv_change":
        item = f"{_REACHED.get(inst.position, ('', '', ''))[2]}.m"
        item += "[0]" if inst.operand.category == "array" else ""
        return record_pair(inst, old, new, also=f" mine{item} = p[1]{item};")
    if inst.edit == "record_kind_change":
        return record_pair(inst, old, new, reads=("m",))
    return record_pair(inst, old, new)


def _whole(inst: Instance, body: Body, added: bool) -> Pair:
    """The record and its functions arrive with the release, or leave with it."""
    reads = ("m",) if body.key == "union" else ()
    full = record_pair(inst, body, body, reads=reads)
    support = includes(lines(*(f.type.header for f in body.fields)), inst.std)
    space = inst.scope if inst.scope.reopen else scope("global")
    beside = space.wrap("int v_version(void);")
    answers = space.wrap("int v_version(void) { return 1; }")
    without = (f"{support}\n{beside}", answers)
    holding = (f"{full.header[0]}\n{beside}", f"{full.source[0]}\n{answers}")
    if added:
        client = f"r += {space.path}v_version();"
        return Pair((without[0], holding[0]), (without[1], holding[1]), client)
    return Pair(
        (holding[0], without[0]),
        (holding[1], without[1]),
        full.client,
        full.client_decl,
    )


UNION_EDITS = (
    "union_member_added_absorbed",
    "union_member_added_grows",
    "union_member_removed_absorbed",
    "union_member_removed_shrinks",
    "union_member_retyped_same_size",
    "union_member_resized",
    "union_member_renamed",
    "union_member_reordered",
    "union_packing_change",
    "union_added",
    "union_removed",
    "union_opaque",
)


def union_pair(inst: Instance) -> Pair:
    m = Field("m", operand(inst.operand, "plain", inst.spelling, inst.std, "VAlias"))
    one, both = replace(fields(A), key="union"), replace(fields(A, m), key="union")
    if inst.edit in ("union_added", "union_removed"):
        return _whole(inst, both, inst.edit == "union_added")
    if inst.edit.startswith("union_member_added"):
        return record_pair(inst, one, both, reads=("a",))
    if inst.edit.startswith("union_member_removed"):
        return record_pair(inst, both, one, reads=("m",))
    if inst.edit in ("union_member_retyped_same_size", "union_member_resized"):
        u = operand(
            valued_as(inst.new_operand, inst.operand),
            "plain",
            inst.spelling,
            inst.std,
            "VOther_",
        )
        return record_pair(inst, both, _union(A, Field("m", u)), reads=("m",))
    if inst.edit == "union_packing_change":
        # One byte more than the operand: the alignment rounds the size up.
        size = max(4, inst.operand.size) + 1
        pad = VType("s", f"char {{}}[{size}]", "{0}", "1")
        old = _union(A, Field("s", pad), m)
        packed = replace(old, attrs="__attribute__((packed))")
        return record_pair(inst, old, packed, reads=("m",))
    new = {
        "union_member_renamed": _union(A, Field("k", m.type, means="m")),
        "union_member_reordered": _union(m, A),
        "union_opaque": replace(both, visible=False),
    }[inst.edit]
    return record_pair(inst, both, new, reads=("m",))


def _union(*fs: Field) -> Body:
    return Body(fs, key="union")


_ARRAYS = (
    "array_grow_shifts",
    "array_shrink_shifts",
    "array_grow_absorbed",
    "array_shrink_absorbed",
)
BIT_EDITS = (
    "field_to_bitfield",
    "bitfield_to_field",
    "bitfield_width_absorbed",
    "bitfield_width_shifts",
    "bitfield_barrier_absorbed",
    "bitfield_barrier_shifts",
)
STRUCT_EDITS = (
    *BIT_EDITS,
    "member_access_change",
    "pointee_rename",
    "record_triviality_change",
    "insert_head_shifts",
    "insert_middle_shifts",
    "insert_tail_shifts",
    "insert_middle_absorbed",
    "insert_tail_absorbed",
    "remove_head_shifts",
    "remove_middle_shifts",
    "remove_tail_shifts",
    "remove_middle_absorbed",
    "remove_tail_absorbed",
    "retype_grows",
    "retype_shrinks",
    "retype_same_layout",
    "retype_align_only",
    "member_rename",
    "reorder",
    "member_cv_change",
    "record_opaque",
    "record_kind_change",
    "packing_change",
    "record_align_change",
    "declaration_text_only",
    "record_added",
    "record_removed",
    *_ARRAYS,
)
