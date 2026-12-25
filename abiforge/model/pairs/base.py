"""The release every pair of edits starts from, and the client written for it.

The declarations are written with each other, so an edit of one is an edit of
what others depend on: ``PcRec`` holds an enum, a typedef, a macro-sized array, a
record, a union, a callback and a template, and functions, methods, virtual
functions and constructors take it by value.
"""

from __future__ import annotations

from abiforge.model.pairs.release import (
    Enum,
    Field,
    Function,
    Object,
    Param,
    Record,
    Release,
)


def _P(name: str, type_: str, weight: int, default: str = "") -> Param:
    return Param(name, type_, default, weight)


def _arguments(*more: Param) -> list[Param]:
    """What a call passes: the record, a typedef, an enum, a pointer, a number."""
    return [
        _P("r", "PcRec", 1),
        _P("a", "PcNum", 2),
        _P("k", "PcKind", 3),
        _P("p", "int *", 4),
        _P("b", "int", 5),
        *more,
    ]


BASE = Release(
    macros={
        "PC_LEN": (None, "6"),
        "PC_STEP": (None, "3"),
        "PC_GONE": (None, "5"),
        "PC_FORM": (None, "7"),
        "PC_TWICE": ("x", "((x) * 2)"),
        "PC_PLUS": ("x", "((x) + 1)"),
    },
    forwards=["PcLost", "PcOpaque"],
    enums={
        "PcKind": Enum("PcKind", [("PC_A", 1), ("PC_B", None), ("PC_C", None)]),
        "PcLevel": Enum(
            "PcLevel", [("PC_LOW", 1), ("PC_MID", None), ("PC_TOP", None)], under="int"
        ),
        "PcMode": Enum(
            "PcMode", [("slow", 1), ("even", None), ("fast", None)], "enum class"
        ),
        "PcOldKind": Enum("PcOldKind", [("PC_OLD", 4)]),
        "PcOldLevel": Enum("PcOldLevel", [("PC_OLD_LOW", 4)], under="int"),
        "PcOldMode": Enum("PcOldMode", [("off", 4)], "enum class"),
    },
    typedefs={
        "PcNum": "typedef int PcNum;",
        "PcSame": "typedef int PcSame;",
        "PcSameToo": "typedef int PcSameToo;",
        "PcHook": "typedef int (*PcHook)(int v);",
        "PcHandle": "typedef struct PcOpaque *PcHandle;",
        "PcOldHook": "typedef int (*PcOldHook)(int v);",
        "PcLink": "typedef PcCell *PcLink;",
    },
    records={
        "PcCell": Record(
            "PcCell",
            [
                Field("key", "long", 1),
                Field("code", "short", 2),
                Field("sub", "short", 3),
                Field("len", "int", 4),
                Field("size", "int", 5),
                Field("edge", "short", 6),
            ],
        ),
        "PcBase": Record("PcBase", [Field("base", "int", 7)]),
        "PcSide": Record("PcSide", [Field("side", "int", 8)]),
        "PcData": Record(
            "PcData",
            [Field("whole", "int", 9), Field("real", "float", 10)],
            key="union",
        ),
        "PcRec": Record(
            "PcRec",
            [
                Field("id", "int", 11),
                Field("tag", "char", 12),
                Field("num", "PcNum", 13),
                Field("kind", "PcKind", 2),
                Field("level", "PcLevel", 2),
                Field("mode", "PcMode", 2),
                Field("text", "char", 7, array="PC_LEN"),
                Field("count", "int", 14),
                Field("lo", "unsigned", 3, bits=4),
                Field("hi", "unsigned", 5, bits=4),
                Field("cell", "PcCell", 1),
                # The library uses one alternative of each union.
                Field("data", "PcData", 1),
                Field("box", "PcBox<int>", 15),
                Field("ratio", "PcData", 2),
                Field("odd", "int", 19),
                Field("", "union { int ax; float ay; }", 0),
                Field("hook", "PcHook", 1),
                Field("last", "long", 16),
            ],
            bases=[("", "PcBase"), ("", "PcSide")],
        ),
        "PcInfo": Record(
            "PcInfo", [Field("info", "int", 17), Field("more", "int", 18, init="3")]
        ),
        "PcSpare": Record("PcSpare", [Field("spare", "int", 0)]),
        # What an alias can name in place of the ones a release drops.
        "PcTwin": Record("PcTwin", [Field("spare", "int", 0)]),
        "PcTwinData": Record(
            "PcTwinData",
            [Field("old_whole", "int", 0), Field("old_real", "float", 0)],
            key="union",
        ),
        "PcTab": Record(
            "PcTab",
            [
                Field("start", "PcHook", 0),
                Field("reserved", "void *", 0),
                Field("stop", "PcHook", 0),
                Field("owner", "PcCell *", 0),
            ],
        ),
        "PcOldData": Record(
            "PcOldData",
            [Field("old_whole", "int", 0), Field("old_real", "float", 0)],
            key="union",
        ),
        # The data members of the classes, which have no text of their own.
        "PcGuard": Record(
            "PcGuard",
            [Field("guard", "int", 0), Field("secret", "int", 0, access="private")],
        ),
        "PcObj": Record("PcObj", [Field("seed", "int", 0), Field("rate", "double", 0)]),
    },
    functions=[
        Function("pc_call", _arguments(_P("c", "int", 6, "PC_STEP")), value=100),
        Function("pc_call", [_P("s", "const char *", 1)], value=200, id="pc_call_text"),
        Function("pc_name", [_P("v", "int", 1)], value=300),
        Function("pc_hook", [_P("h", "PcHook", 0), _P("v", "int", 1)], value=310),
        Function("pc_ops", [_P("t", "const PcTab *", 0)], value=320),
        Function("pc_link", [_P("l", "PcLink", 0)], value=330),
        Function("pc_open", [_P("h", "PcHandle", 0)], value=340),
        Function(
            "pc_ver", [_P("r", "PcRec", 1), _P("v", "int", 2)], 350, scope="pc_v1"
        ),
        Function("pc_flat", [_P("r", "PcRec", 1), _P("v", "int", 2)], 360, scope="pcn"),
        Function("pc_twice", [_P("v", "int", 2)], value=0, where="inline"),
        Function("pc_plain", [_P("v", "int", 1)], value=1, where="inline"),
        Function("pc_fixed", [], value=370, where="inline", constexpr=True),
        Function("PcObj", [_P("v", "int", 1)], value=400, scope="PcObj", id="ctor"),
        Function(
            "PcObj",
            [_P("r", "PcRec", 1), _P("v", "int", 1)],
            value=410,
            scope="PcObj",
            id="ctor_rec",
        ),
        Function(
            "PcObj",
            [_P("s", "const char *", 1)],
            value=420,
            scope="PcObj",
            explicit=True,
            id="ctor_text",
        ),
        Function("get", _arguments(_P("c", "int", 6, "4")), value=500, scope="PcObj"),
        Function(
            "get",
            [_P("s", "const char *", 1)],
            value=510,
            scope="PcObj",
            const=True,
            id="get_text",
        ),
        Function("hold", [_P("v", "int", 1)], value=515, scope="PcObj"),
        Function("make", [_P("v", "int", 1)], value=520, scope="PcObj", static=True),
        Function("quiet", [_P("v", "int", 1)], value=530, scope="PcObj", noexcept=True),
        Function("near", [_P("v", "int", 1)], value=540, scope="PcObj", where="inline"),
        Function("at", [_P("v", "int", 1)], 542, "const int &", scope="PcObj"),
        Function(
            "same", [_P("v", "T", 1)], 544, scope="PcObj", where="inline", template=True
        ),
        Function(
            "fixed", [], 546, scope="PcObj", where="inline", constexpr=True, static=True
        ),
        Function(
            "operator PcMode", [], 2, "PcMode", scope="PcObj", const=True, id="to_mode"
        ),
        Function("operator+", [_P("v", "int", 1)], value=550, scope="PcObj", id="plus"),
        Function(
            "hidden", [_P("v", "int", 1)], value=560, scope="PcObj", access="private"
        ),
        Function(
            "operator-",
            [_P("o", "const PcObj &", 0), _P("v", "int", 1)],
            value=570,
            id="minus",
        ),
        Function("pc_obj", [_P("o", "PcObj", 1), _P("v", "int", 1)], value=580),
        Function("PcGuard", [], scope="PcGuard", id="guard_ctor"),
        Function(
            "PcGuard", [_P("o", "const PcGuard &", 0)], scope="PcGuard", id="guard_copy"
        ),
        Function("~PcGuard", [], scope="PcGuard"),
        Function("pc_guard", [_P("g", "PcGuard", 1), _P("r", "PcRec", 1)], value=590),
        Function(
            "must", [_P("v", "int", 1)], 592, scope="PcPure", virtual=True, pure=True
        ),
        Function("may", [_P("r", "PcRec", 1)], 594, scope="PcPure", virtual=True),
        Function("pc_pure", [_P("s", "PcPure *", 0), _P("v", "int", 1)], 596),
        Function(
            "area",
            [_P("r", "PcRec", 1), _P("v", "int", 1)],
            value=600,
            scope="PcShape",
            virtual=True,
        ),
        Function("edge", [_P("v", "int", 1)], 610, scope="PcShape", virtual=True),
        Function("rim", [_P("v", "int", 1)], 620, scope="PcShape", virtual=True),
        Function("flat", [_P("v", "int", 1)], 630, scope="PcShape"),
        Function("top", [_P("v", "int", 1)], 635, scope="PcShape", virtual=True),
        Function("PcRound", [], 0, scope="PcRound", id="round_ctor"),
        Function(
            "edge",
            [_P("v", "int", 1)],
            610,
            scope="PcRound",
            virtual=True,
            override=True,
            id="round_edge",
        ),
        Function("pc_draw", [_P("s", "PcShape *", 0), _P("v", "int", 1)], 650),
    ],
    objects={
        "pc_count": Object("pc_count", "int @", "700"),
        "pc_rate": Object("pc_rate", "int @", "710"),
        "pc_old_count": Object("pc_old_count", "int @", "720"),
        "pc_pair": Object("pc_pair", "int @[2]", "{ 730, 731 }", const=True),
    },
    statics={
        "limit": ("static const int limit = 4;", "const int PcObj::limit;"),
        "total": ("static int total;", "int PcObj::total = 740;"),
        "old_total": ("static int old_total;", "int PcObj::old_total = 750;"),
        "own_total": (
            "private: static int own_total; public:",
            "int PcObj::own_total = 760;",
        ),
    },
    members={
        "friend_peek": "friend int pc_peek(const PcObj &o) { return o.seed; }",
        "friend_class": "friend class PcFriend;",
        "as": "template <class T> int as(T v) { return (int)v + 1; }",
        "nested": "struct Item { int item; };",
    },
    class_bases={"PcRound": ["PcShape"]},
    final=set(),
    texts={
        "early:box": "template <class T, int N = 2> struct PcBox "
        "{ T v; int width() const { return N; } int first() const { return (int)v; } };",
        "early:partial": "template <class T> struct PcBox<T *, 2> "
        "{ int width() const { return 9; } };",
        "early:old": "template <class T> struct PcOldBox { T v; };",
        "max": "template <class T> T pc_max(T a, T b) { return a < b ? b : a; }",
        "min": "template <class T> T pc_min(T a, T b) { return a < b ? a : b; }",
        "alias": "template <class T> using PcWide = PcBox<T, 3>;",
        "old_alias": "template <class T> using PcOldWide = PcBox<T, 3>;",
        "namespace": "namespace pcn { struct PcIn { int in; }; struct PcTwo { long two; }; }",
        "using": "using pcn::PcIn;",
        "using_far": "namespace pcf { struct PcOut { int out; }; } using pcf::PcOut;",
        "directive": "namespace pcd { struct PcFar { int far; }; } using namespace pcd;",
        "ns_alias": "namespace pcs = pcn;",
    },
    inline_namespaces={"pc_v1"},
)

#: What the client writes, one line of output each: ``(tag, statements)`` that
#: set ``x``. ``AbiLean.ApiBasis.Pairs.uses`` lists the same uses.
_ARGS = "r, 3, PC_B, &n, 5"
#: A program hands what it got from one part of an API to another: here every
#: name a release may drop, and then ``n``, ``a`` and ``b`` in each kind of call.
_OLD = (
    "PcSame a = PC_GONE - 2; PcSameToo a2 = a; PcSpare s; s.spare = PC_TWICE(2);"
    " PcOldKind k = PC_OLD; PcOldLevel k2 = PC_OLD_LOW; PcOldMode k3 = PcOldMode::off;"
    " PcOldData d; d.old_whole = PC_PLUS(4) + (PC_FORM - 8 < 0); PcLost *lost = 0;"
    " PcIn in; in.in = pc_plain(0) + pc_twice(1); PcFar far; far.far = pc_min(1, 2);"
    " pcs::PcIn in2; in2.in = 1; PcOut out; out.out = pc_fixed(); PcOldBox<int> box;"
    " box.v = 1; PcObj::Item item; item.item = pc_max(1, 2); PcOldWide<PcSame> wide;"
    " PcWide<PcSame> wider; PcInfo info{};"
    " int b = a2 + s.spare + k + k2 + (int)k3 + d.old_whole + (lost ? 1 : 0) + in.in"
    " + far.far + in2.in + out.out + box.v + item.item + wide.width() + wider.width()"
    " + info.more + pc_old_count + PcObj::old_total + PcObj::limit + PcObj::total; "
)
USES: tuple[tuple[str, str], ...] = (
    ("record", "x = pc_sum(v, 2) + (int)v[1].last + v[1].id;"),
    (
        "members",
        "x = r.id + r.tag + r.num + r.kind + r.level + (int)r.mode + r.count"
        " + r.lo + r.hi + (int)r.last + 2 * r.base + r.side + (r.hook ? 1 : 0);",
    ),
    ("array", "x = 0; for (int i = 0; i < 4; ++i) x += r.text[i];"),
    (
        "cell",
        "x = (int)r.cell.key + r.cell.code + r.cell.sub + r.cell.len + r.cell.size"
        " + r.cell.edge;",
    ),
    (
        "union",
        "x = r.data.whole + (int)r.ratio.real; r.ratio.real = 3; x += pc_sum(&r, 1);",
    ),
    (
        "writes",
        "r.id = 21; r.tag = 22; r.count = 23; r.last = 24; r.cell.len = 25;"
        " r.cell.edge = 26; x = pc_sum(&r, 1);",
    ),
    (
        "bits",
        "PcRec w; memset((void *)&w, 0x77, sizeof w); w.lo = 3; w.hi = 5;"
        " x = pc_bits(&w);",
    ),
    ("anonymous", "r.ax = 3; x = r.ax; r.ay = 4; x += (int)r.ay;"),
    ("aggregate", "PcCell j = {1, 2, 3, 4, 5, 6}; x = (int)j.key * 9 + (int)j.len;"),
    (
        "info",
        "PcInfo i{}; x = 100 * i.more; pc_info_fill(&i);"
        " x += i.info + i.more + pc_info_sum(&i);",
    ),
    ("spare", "PcSpare s; s.spare = 1; x = s.spare;"),
    ("call", f"x = pc_call({_ARGS});"),
    ("call_text", 'x = pc_call("a");'),
    ("name", "x = pc_name(1);"),
    ("hook", "PcHook h = pc_cb; x = pc_hook(h, 1) + (*h)(1);"),
    ("old_hook", "PcOldHook h = pc_cb; x = h(1);"),
    (
        "ops",
        "PcTab t[2]; for (PcTab &e : t) { e.start = e.stop = pc_cb; e.owner = &r.cell; }"
        " x = pc_ops(t);",
    ),
    ("link", "PcLink l = &r.cell; x = pc_link(l);"),
    ("handle", "PcHandle h = 0; struct PcOpaque *o = h; x = pc_open(o);"),
    ("lost", "PcLost *l = 0; x = l ? 1 : 0;"),
    ("version", "x = pc_ver(r, 1);"),
    ("namespace", "x = pcn::pc_flat(r, 1);"),
    ("inline", "x = pc_twice(2) + pc_plain(1);"),
    ("constant_call", "constexpr int c = pc_fixed(); x = c;"),
    ("macros", "x = PC_LEN * 100 + PC_STEP;"),
    ("macro_gone", "x = PC_GONE;"),
    ("macro_form", "x = PC_FORM - 8 < 0;"),
    ("macro_call", "x = PC_TWICE(4);"),
    ("macro_plus", "x = PC_PLUS(4);"),
    ("enum", "x = PC_A * 100 + PC_B * 10 + PC_C; int w = PC_B; x += w;"),
    ("enum_fixed", "x = PC_LOW * 100 + PC_MID * 10 + PC_TOP;"),
    (
        "enum_class",
        "x = (int)PcMode::slow * 100 + (int)PcMode::even * 10 + (int)PcMode::fast;",
    ),
    ("enum_old", "PcOldKind k = PC_OLD; x = k;"),
    ("enum_fixed_old", "PcOldLevel k = PC_OLD_LOW; x = k;"),
    ("enum_class_old", "PcOldMode k = PcOldMode::off; x = (int)k;"),
    ("typedef", "PcNum q = 2; PcSame s = 1; PcSameToo t = 1; x = (int)q + s + t;"),
    ("old_union", "PcOldData d; d.old_whole = 1; x = d.old_whole;"),
    ("ctor", "PcObj o(1); PcObj c = o; c = o; x = c.seed;"),
    ("ctor_convert", "PcObj o = 1; x = o.seed;"),
    ("ctor_rec", "PcObj o(r, 1); x = o.seed;"),
    ("ctor_text", 'PcObj o("a"); x = o.seed;'),
    ("by_value", "PcObj o(1); x = pc_obj(o, 1);"),
    ("method", f"PcObj o(1); x = o.get({_ARGS});"),
    ("method_text", 'const PcObj o(1); x = o.get("a");'),
    ("method_hold", "PcObj o(1); x = o.hold(1);"),
    ("method_static", "x = PcObj::make(1);"),
    ("method_quiet", "PcObj o(1); x = o.quiet(1) + noexcept(o.quiet(1));"),
    ("method_inline", "PcObj o(1); x = o.near(1);"),
    ("method_reference", "PcObj o(1); x = (int)o.at(1);"),
    ("method_template", "PcObj o(1); x = o.same(1);"),
    ("method_constant", "constexpr int c = PcObj::fixed(); x = c;"),
    ("conversion", "PcObj o(1); PcMode m = o; x = (int)m;"),
    ("guard", "PcGuard g; g.guard = 1; x = pc_guard(g, r) + noexcept(g.~PcGuard());"),
    (
        "pure",
        "PcMinePure m; PcPure *q = &m; x = q->must(1) + q->may(r) + pc_pure(q, 1);",
    ),
    ("operator", "PcObj o(1); x = o + 1;"),
    ("operator_free", "PcObj o(1); x = o - 1;"),
    ("friend", "PcObj o(1); x = pc_peek(o);"),
    ("member_template", "PcObj o(1); x = o.as(2) + o.as<int>(2);"),
    ("nested", "PcObj::Item i; i.item = 1; x = i.item;"),
    ("virtual", "PcRound s; PcShape *q = &s; x = q->area(r, 1) + q->edge(1);"),
    (
        "virtual_more",
        "PcShape s; PcShape *q = &s; x = q->rim(1) + q->top(1) + q->flat(1);",
    ),
    (
        "derived",
        "PcMine m; PcMineRound w; x = pc_draw(&m, 1) + m.area(r, 1) + w.rim(1);",
    ),
    ("object", "x = (pc_count > 0) + (int)pc_rate; pc_count = 702;"),
    ("object_old", "x = pc_old_count;"),
    ("object_pair", "x = pc_pair[0] + pc_pair[1] + (pc_pair_last() - 700) / 100;"),
    ("static_const", "PcBox<int, PcObj::limit> b; x = PcObj::limit + b.width();"),
    ("static_member", "x = PcObj::total; PcObj::total = 741;"),
    ("static_old", "x = PcObj::old_total;"),
    ("box", "PcBox<int> b = r.box; x = b.v + b.width() + b.first();"),
    ("box_pointer", "PcBox<int *> b; x = b.width();"),
    ("box_old", "PcOldBox<int> b; b.v = 1; x = b.v;"),
    ("function_template", "x = pc_max(1, 2) + pc_max<int>(1, 2);"),
    ("function_template_old", "x = pc_min(1, 2);"),
    ("alias", "PcWide<int> w; x = w.width();"),
    ("alias_old", "PcOldWide<int> w; x = w.width();"),
    ("using_far", "PcOut o; o.out = 1; x = o.out;"),
    ("using", "PcIn i; i.in = 1; x = i.in;"),
    ("using_directive", "PcFar i; i.far = 1; x = i.far;"),
    ("mixed_record", _OLD + "PcRec q = r; q.count = b; q.num = a; x = pc_sum(&q, 1);"),
    ("mixed_union", _OLD + "PcData q; q.whole = b; r.data = q; x = q.whole + a;"),
    (
        "mixed_call",
        _OLD + "x = pc_call(r, a, PC_B, &b, b) + pc_ver(r, b) + pc_name(a);",
    ),
    (
        "mixed_method",
        _OLD + "PcObj o(1); x = o.get(r, a, PC_B, &b, b) + o.hold(b) + pc_peek(o)"
        " + o.as(b) + o.quiet(b) + PcObj::make(b);",
    ),
    (
        "mixed_special",
        _OLD + "PcObj o(r, b); PcGuard g; g.guard = b; PcMode m = o;"
        " x = o.seed + pc_guard(g, r) + pc_obj(o, a) + (int)m;",
    ),
    ("mixed_operator", _OLD + "PcObj o(a); x = (o + b) + (o - b);"),
    (
        "mixed_virtual",
        _OLD
        + "PcRound round; PcShape *q = &round; x = q->area(r, b) + q->edge(b) + q->rim(a)"
        " + pc_draw(q, b);",
    ),
    (
        "mixed_callback",
        _OLD + "PcOldHook old = pc_cb; PcHook h = old; PcTab t[2];"
        " t[0].start = t[1].stop = h; x = pc_hook(h, b) + pc_ops(t);",
    ),
    ("mixed_object", _OLD + "pc_count = b; pc_rate = a; x = pc_count + (int)pc_rate;"),
    (
        "mixed_template",
        _OLD + "PcBox<PcSame> q; q.v = b; x = q.first() + pc_max(a, b);",
    ),
    ("namespace_alias", "pcs::PcIn i; i.in = 1; x = i.in;"),
)

_CLIENT_HEAD = """\
#include "edit_seed.h"
extern "C" int printf(const char *, ...);
extern "C" void *memset(void *, int, unsigned long);
static int pc_cb(int v) { return v + 1; }
struct PcMine : PcShape {
  int rim(int v) override { return v + 2; }
};
struct PcMineRound : PcRound {};
struct PcMinePure : PcPure {
  int must(int v) override { return v + 3; }
};
int main() {
  static PcRec v[2]; memset((void *)v, 0x11, sizeof v); pc_fill(v, 2);
  static PcRec r; memset((void *)&r, 0x11, sizeof r); pc_fill(&r, 1);
  int n = 4;
"""


def client() -> str:
    lines = [
        f'  {{ int x = 0; {body} printf("{tag}=%d\\n", x); }}' for tag, body in USES
    ]
    return _CLIENT_HEAD + "\n".join(lines) + "\n  return 0;\n}\n"
