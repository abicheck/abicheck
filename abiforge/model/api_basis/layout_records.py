"""Records of the ``cxx_layout`` family, and their edits."""

from __future__ import annotations

from collections.abc import Sequence

from abiforge.model.api_basis.core import ApiEdit, Fixture
from abiforge.model.api_basis.layout_edits import edit

FIXTURES: dict[str, Fixture] = {}
EDITS: tuple[ApiEdit, ...] = ()


# --- records ---------------------------------------------------------------


def record_text(
    name: str, members: Sequence[str], *, head: str = "struct", opaque: bool = False
) -> tuple[str, str]:
    """``(header, source)`` of a record whose array the library fills and sums.

    Each member is ``"<declaration>=<value>"``; an array is filled element by
    element and summed as "every element holds the value". A member filled with
    zero is one the library does not ask an old client for, so it is not summed.
    """
    decls, fill, total = [], [], []
    for member in members:
        decl, _, value = member.partition("=")
        decls.append(f"{decl};")
        field = decl.split(":")[0].split()[-1].lstrip("*")
        if "[" in field:
            field = field.split("[")[0]
            fill.append(f"for (auto &x : p->{field}) x = {value};")
            total.append(
                f"[p] {{ for (auto x : p->{field}) if (x != {value}) return 0; "
                "return 1; }()"
            )
        else:
            fill.append(f"p->{field} = {value};")
            if value != "0":
                total.append(f"(int)p->{field}")
    low = name.lower()
    body = f"{head} {name} {{ {' '.join(decls)} }};"
    functions = (
        f"void {low}_fill({name} *p, int n); int {low}_sum(const {name} *p, int n);"
    )
    source = (
        f"void {low}_fill({name} *p, int n) "
        f"{{ for (; n; ++p, --n) {{ {' '.join(fill)} }} }}\n"
        f"int {low}_sum(const {name} *p, int n) "
        f"{{ int r = 0; for (; n; ++p, --n) r += {' + '.join(total)}; return r; }}"
    )
    if opaque:
        return f"struct {name};\n{functions}", f"{body}\n{source}"
    return f"{body}\n{functions}", source


def _record(name: str, members: Sequence[str], reads: Sequence[str]) -> Fixture:
    """A client with an array of two records. It reads the members *reads* the
    library filled in and has the library read what it wrote itself, over
    memory that is not zero: a moved member, another array stride and a value
    of another width each change the result."""
    header, source = record_text(name, members)
    low = name.lower()
    uses = " ".join(
        f"r += {10**k} * (int)(v[0].{read} + v[1].{read});"
        for k, read in enumerate(reads)
    )
    writes = "; ".join(f"v[0].{read} = {k + 1}" for k, read in enumerate(reads))
    client = (
        f"{name} v[2]; memset((void *)v, 0x11, sizeof v); {low}_fill(v, 2); {uses} "
        f"r += {low}_sum(v, 2); memset((void *)v, 0x11, sizeof v); {writes}; "
        f"r += {low}_sum(v, 1);"
    )
    return Fixture("struct", header, client, source, "#include <string.h>")


_PACKET = ("int id=1", "short kind=2", "int length=3")
_FRAME = ("int id=1", "short kind=2", "short flags=3", "int length=4")
_ENTRY = ("long id=1", "int kind=2", "short flags=3")
_FLAGS = ("int a=1", "int b=2", "int c=3")
_BITS = ("unsigned a : 8=1", "unsigned b : 8=2", "int c=3")

FIXTURES |= {
    "packet": _record("LyPacket", _PACKET, ("id", "kind", "length")),
    "frame": _record("LyFrame", _FRAME, ("id", "kind", "flags", "length")),
    "entry": _record("LyEntry", _ENTRY, ("id", "kind", "flags")),
    "flags": _record("LyFlags", _FLAGS, ("a", "b", "c")),
    "bits": _record("LyBits", _BITS, ("a", "b", "c")),
}

_label_header, _label_source = record_text(
    "LyLabel", ("int id=1", "char text[6]=7", "int hash=3")
)
_CHECK = "{ int ok = 1; for (char x : v.%s) ok &= x == 7; r += ok; }"
FIXTURES["label"] = Fixture(
    "struct",
    _label_header,
    # Both directions: the client reads each element the library wrote, and
    # writes each element the library then checks.
    "LyLabel v; memset((void *)&v, 0x11, sizeof v); lylabel_fill(&v, 1); "
    + _CHECK % "text"
    + " r += 10 * (v.id + v.hash); memset((void *)&v, 0x11, sizeof v); "
    "for (char &x : v.text) x = 7; v.id = v.hash = 0; r += 100 * lylabel_sum(&v, 1);",
    _label_source,
    "#include <string.h>",
)
_raw_header, _raw_source = record_text("LyRaw", ("char tag=1", "char raw[4]=7"))
FIXTURES["raw"] = Fixture(
    "struct",
    _raw_header,
    "LyRaw v; memset((void *)&v, 0x11, sizeof v); lyraw_fill(&v, 1); "
    + _CHECK % "raw"
    + " r += 10 * v.tag;",
    _raw_source,
    "#include <string.h>",
)
_SAMPLE_BODY = (
    "void lysample_fill(LySample *p) {{ p->value = {}; }}\n"
    "int lysample_sum(const LySample *p) {{ return (int)p->value; }}"
)
_SAMPLE = (
    "struct LySample {{ {} value; }};\n"
    "void lysample_fill(LySample *p); int lysample_sum(const LySample *p);"
)
FIXTURES |= {
    "sample": Fixture(
        "struct",
        _SAMPLE.format("int"),
        "LySample v; lysample_fill(&v); r += (int)v.value + 10 * lysample_sum(&v);",
        _SAMPLE_BODY.format("5"),
    ),
    "ticket": Fixture(
        "struct",
        "struct LyTicket { int id; int price; };\n"
        "LyTicket ly_ticket(int id); int ly_price(const LyTicket *t);",
        "LyTicket t = ly_ticket(4); t.price = 6; r += t.id + ly_price(&t);",
        "LyTicket ly_ticket(int id) { LyTicket t = { id, 0 }; return t; }\n"
        "int ly_price(const LyTicket *t) { return t->price; }",
    ),
    # The library sets only ``value``, and the client reads only that.
    "choice": Fixture(
        "struct",
        "struct LyChoice { int code; int value; };\nvoid ly_choice_fill(LyChoice *c);",
        "LyChoice v; ly_choice_fill(&v); r += v.value;",
        "void ly_choice_fill(LyChoice *c) { c->value = 7; }",
    ),
    "session": Fixture(
        "struct",
        "struct LySession;\n"
        "LySession *ly_session_new(int id); int ly_session_id(const LySession *s);\n"
        "void ly_session_free(LySession *s);",
        "LySession *s = ly_session_new(4); r += ly_session_id(s); ly_session_free(s);",
        "struct LySession { int id; };\n"
        "LySession *ly_session_new(int id) { return new LySession{id}; }\n"
        "int ly_session_id(const LySession *s) { return s->id; }\n"
        "void ly_session_free(LySession *s) { delete s; }",
    ),
    "node": Fixture(
        "struct",
        "struct LyOwner { int tag; };\n"
        "struct LyNode { LyOwner *owner; int value; };\n"
        "void ly_node_init(LyNode *n);",
        "LyNode n; ly_node_init(&n); LyOwner *o = n.owner; r += o->tag + n.value;",
        "static LyOwner s_owner = { 3 };\n"
        "void ly_node_init(LyNode *n) { n->owner = &s_owner; n->value = 4; }",
    ),
}


def _members(
    name: str,
    cls: str,
    fixture: str,
    outcome: str,
    why: str,
    members: Sequence[str],
    kinds: str = "",
    any_of: str = "",
    verdict_max: str | None = None,
    needs: tuple[str, ...] = (),
    **kwargs: object,
) -> ApiEdit:
    record = {
        "packet": "LyPacket",
        "frame": "LyFrame",
        "entry": "LyEntry",
        "flags": "LyFlags",
        "bits": "LyBits",
        "label": "LyLabel",
        "raw": "LyRaw",
    }[fixture]
    text = record_text(record, members, **kwargs)  # type: ignore[arg-type]
    return edit(
        name,
        f"struct/{cls}",
        fixture,
        outcome,
        why,
        text,
        kinds,
        any_of,
        verdict_max,
        needs,
    )


_PSABI = "System V psABI 3.1.2: "
#: Who raises the ceiling of an edit that padding absorbs: a stripped library
#: does not show the flag, and under it the member moves the ones behind it.
_PACKED = "a client of a library built with -fpack-struct would break"
_MOVED = "TYPE_FIELD_OFFSET_CHANGED"
_SIZED = "TYPE_SIZE_CHANGED"
_TYPED = "TYPE_FIELD_TYPE_CHANGED"
_GONE = "TYPE_FIELD_REMOVED"

EDITS += (
    _members(
        "used_member_inserted_first",
        "insert_head_shifts",
        "packet",
        "breaks/accepts",
        _PSABI + "every member moves behind the new first one",
        ("int version=0", *_PACKET),
        any_of=f"{_MOVED} {_SIZED}",
    ),
    _members(
        "used_member_inserted_before_last",
        "insert_middle_shifts",
        "packet",
        "breaks/accepts",
        _PSABI + "the last member moves and the record grows",
        ("int id=1", "short kind=2", "int flags=0", "int length=3"),
        any_of=f"{_MOVED} {_SIZED}",
    ),
    _members(
        "used_member_inserted_in_gap",
        "insert_middle_absorbed",
        "packet",
        "keeps/accepts",
        _PSABI + "the new member takes the two bytes before an aligned int; " + _PACKED,
        ("int id=1", "short kind=2", "short flags=0", "int length=3"),
        "TYPE_FIELD_ADDED_COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        needs=("natural_layout",),
    ),
    _members(
        "used_record_member_appended",
        "insert_tail_shifts",
        "packet",
        "breaks/accepts",
        "The client's array element is the old size; the library writes the new",
        (*_PACKET, "int checksum=0"),
        any_of=_SIZED,
    ),
    _members(
        "used_record_member_appended_in_padding",
        "insert_tail_absorbed",
        "entry",
        "keeps/accepts",
        _PSABI + "the new member takes the tail padding of a POD record; " + _PACKED,
        (*_ENTRY, "short extra=0"),
        "TYPE_FIELD_ADDED_COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        needs=("natural_layout",),
    ),
    _members(
        "used_first_member_removed",
        "remove_head_shifts",
        "packet",
        "breaks/rejects",
        "Every member moves, and the client names the removed one",
        _PACKET[1:],
        any_of=f"{_GONE} {_MOVED}",
    ),
    _members(
        "used_middle_member_removed",
        "remove_middle_shifts",
        "packet",
        "breaks/rejects",
        "The last member moves, and the client names the removed one",
        (_PACKET[0], _PACKET[2]),
        any_of=f"{_GONE} {_MOVED}",
    ),
    _members(
        "used_middle_member_removed_into_gap",
        "remove_middle_absorbed",
        "frame",
        "breaks/rejects",
        "No member moves, but the library no longer writes the one the client reads",
        (*_FRAME[:2], _FRAME[3]),
        any_of=_GONE,
    ),
    _members(
        "used_last_member_removed",
        "remove_tail_shifts",
        "packet",
        "breaks/rejects",
        "The record shrinks, and the client names the removed member",
        _PACKET[:2],
        any_of=f"{_GONE} {_SIZED}",
    ),
    _members(
        "used_last_member_removed_into_padding",
        "remove_tail_absorbed",
        "entry",
        "breaks/rejects",
        "The size stays, but the library no longer writes the member",
        _ENTRY[:2],
        any_of=_GONE,
    ),
    _members(
        "used_members_reordered",
        "reorder",
        "packet",
        "breaks/accepts",
        "Two members trade offsets; the source names them, not their places",
        (_PACKET[2], _PACKET[1], _PACKET[0]),
        any_of=_MOVED,
    ),
    _members(
        "used_member_widened",
        "retype_grows",
        "packet",
        "breaks/accepts",
        "Widening int to 64 bits moves the members behind it; the values are the same",
        ("__INT64_TYPE__ id=1", *_PACKET[1:]),
        any_of=f"{_TYPED} {_SIZED}",
        needs=("wide_long",),
    ),
    _members(
        "used_member_narrowed",
        "retype_shrinks",
        "packet",
        "breaks/accepts",
        "The narrowed member moves into the gap behind kind: offset 8 to 6, size "
        "12 to 8, so the old client reads it and the next record elsewhere",
        (*_PACKET[:2], "short length=3"),
        any_of=_TYPED,
    ),
    _members(
        "used_member_aligned",
        "retype_align_only",
        "raw",
        "breaks/accepts",
        _PSABI + "alignas moves the member without changing its type or size",
        ("char tag=1", "alignas(4) char raw[4]=7"),
        any_of=f"{_MOVED} {_SIZED}",
        needs=("natural_layout",),
    ),
    _members(
        "used_array_grown",
        "array_grow_shifts",
        "label",
        "breaks/accepts",
        "The member behind the longer array moves",
        ("int id=1", "char text[12]=7", "int hash=3"),
        any_of=f"{_MOVED} {_SIZED}",
    ),
    _members(
        "used_array_grown_into_padding",
        "array_grow_absorbed",
        "label",
        "breaks/accepts",
        "Nothing moves, but the library reads two elements the client never wrote",
        ("int id=1", "char text[8]=7", "int hash=3"),
        any_of=_TYPED,
    ),
    _members(
        "used_array_shrunk",
        "array_shrink_shifts",
        "label",
        "breaks/accepts",
        "The member behind the shorter array moves",
        ("int id=1", "char text[2]=7", "int hash=3"),
        any_of=f"{_MOVED} {_SIZED}",
    ),
    _members(
        "used_array_shrunk_into_padding",
        "array_shrink_absorbed",
        "label",
        "breaks/accepts",
        "Nothing moves, but the client reads an element the library no longer writes",
        ("int id=1", "char text[5]=7", "int hash=3"),
        any_of=_TYPED,
    ),
    _members(
        "used_member_became_bitfield",
        "field_to_bitfield",
        "flags",
        "breaks/accepts",
        "The library writes 8 of the 32 bits the old client reads",
        (_FLAGS[0], "int b : 8=2", _FLAGS[2]),
        "FIELD_BITFIELD_CHANGED",
    ),
    _members(
        "used_bitfield_became_member",
        "bitfield_to_field",
        "bits",
        "breaks/accepts",
        "The bit-field behind it moves to the next storage unit",
        ("unsigned a=1", *_BITS[1:]),
        any_of="FIELD_BITFIELD_CHANGED|TYPE_FIELD_OFFSET_CHANGED",
    ),
    _members(
        "used_bitfield_widened_in_unit",
        "bitfield_width_absorbed",
        "bits",
        "breaks/accepts",
        "The unit has room, but a value now has bits the old client does not write",
        (_BITS[0], "unsigned b : 12=2", _BITS[2]),
        "FIELD_BITFIELD_CHANGED",
    ),
    _members(
        "used_member_renamed",
        "member_rename",
        "packet",
        "keeps/rejects",
        "A member name is in no binary, and is what the source uses",
        (*_PACKET[:2], "int size=3"),
        "FIELD_RENAMED",
    ),
    _members(
        "used_record_packed",
        "packing_change",
        "packet",
        "breaks/accepts",
        "packed drops the padding before the last member",
        _PACKET,
        any_of=f"{_MOVED} {_SIZED}",
        head="struct __attribute__((packed))",
        needs=("natural_layout",),
    ),
    _members(
        "used_record_overaligned",
        "record_align_change",
        "packet",
        "breaks/accepts",
        "alignas rounds the size up, so the client's array has another stride",
        _PACKET,
        any_of=f"{_SIZED} TYPE_ALIGNMENT_CHANGED",
        head="struct alignas(16)",
    ),
    _members(
        "used_record_became_opaque",
        "record_opaque",
        "packet",
        "keeps/rejects",
        "The library's record is unchanged; the source needs a complete type",
        _PACKET,
        "TYPE_BECAME_OPAQUE",
        opaque=True,
    ),
    edit(
        "used_member_became_float",
        "struct/retype_same_layout",
        "sample",
        "breaks/accepts",
        "Same offset and size, but the old client reads float bits as an int",
        (_SAMPLE.format("float"), _SAMPLE_BODY.format("5.0f")),
        any_of=_TYPED,
    ),
    edit(
        "used_record_became_union",
        "struct/record_kind_change",
        "choice",
        "breaks/accepts",
        "Every member of a union is at offset zero",
        (FIXTURES["choice"].header.replace("struct LyChoice", "union LyChoice"), None),
        "TYPE_KIND_CHANGED",
    ),
    edit(
        "used_member_became_const",
        "struct/member_cv_change",
        "ticket",
        "keeps/rejects",
        "[dcl.type.cv]/4: a const member cannot be assigned; const has no layout",
        (
            FIXTURES["ticket"].header.replace("int price", "const int price"),
            None,
        ),
        "FIELD_BECAME_CONST",
    ),
    edit(
        "used_member_became_private",
        "struct/member_access_change",
        "ticket",
        "keeps/rejects",
        "[class.access]: a private member cannot be named; access has no layout",
        (
            "class LyTicket { public: int id; private: int price;\n"
            "friend LyTicket ly_ticket(int id); friend int ly_price(const LyTicket *t); "
            "};\nLyTicket ly_ticket(int id); int ly_price(const LyTicket *t);",
            "LyTicket ly_ticket(int id) { LyTicket t; t.id = id; t.price = 0; return t; }\n"
            "int ly_price(const LyTicket *t) { return t->price; }",
        ),
        any_of="FIELD_ACCESS_CHANGED|STANDARD_LAYOUT_LOST",
    ),
    edit(
        "used_opaque_record_defined",
        "struct/record_defined",
        "session",
        "keeps/accepts",
        "Code that only holds pointers never asked for the definition; a client "
        "that now embeds the record breaks with its next change",
        (
            FIXTURES["session"].header.replace(
                "struct LySession;", "struct LySession { int id; };"
            ),
            FIXTURES["session"].source.split("\n", 1)[1],
        ),
        "OPAQUE_INVARIANT_BROKEN",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    edit(
        "used_member_pointee_renamed",
        "struct/pointee_rename",
        "node",
        "keeps/rejects",
        "A pointer's layout does not depend on its target; the source names it",
        (
            FIXTURES["node"].header.replace("LyOwner", "LyHolder"),
            FIXTURES["node"].source.replace("LyOwner", "LyHolder"),
        ),
        any_of="DECLARATION_RENAMED|TYPE_REMOVED|TYPE_FIELD_TYPE_CHANGED",
    ),
    edit(
        "used_record_declared_later",
        "struct/declaration_text_only",
        "node",
        "keeps/accepts",
        "Where in the header a definition stands is in no type",
        (
            "// The owner of a node.\n\nstruct LyOwner { int tag; };\n\n"
            "void ly_node_init(struct LyNode *n);\n"
            "struct LyNode {\n  LyOwner *owner;\n  int value;\n};",
            None,
        ),
    ),
)
