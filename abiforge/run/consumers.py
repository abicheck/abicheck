"""Consumer programs for the execution oracle, one set per seed.

Each consumer *shape* is a ``main`` written against the seed's **base**
(old) header, the way a downstream program built before the edit would be.
Its output depends on the library's behavior in a way an ABI break perturbs:

- ``call``: calls functions with fixed arguments (signatures, by-value structs);
- ``alloc``: allocates ``struct rec`` itself and lets the library fill it
  (size: bytes written past or short of the consumer's ``sizeof``);
- ``field``: writes and reads an exported variable (copy relocation size);
- ``enum``: passes enumerators to a function that maps them by name;
- ``derive``: subclasses ``Shape`` and calls virtuals both ways (vtable);
- ``modern``: empty-member layout, scoped enum, a function template;
- ``stdlib``: ``std::string`` across the boundary (dual ABI).

C shapes are C89 and also compile as C++ (the C++ seed has the same core).
"""

from __future__ import annotations

from abiforge.model.api_basis import FAMILIES as API_FAMILIES
from abiforge.model.api_names_seed import CLIENTS as NAME_CLIENTS
from abiforge.model.binary_facts_seed import CLIENTS as BINARY_FACT_CLIENTS
from abiforge.model.fragments import LAYOUT_FIXTURES, consumer_text
from abiforge.model.linux_map_seed import CLIENTS as MAP_CLIENTS

_C_CALL = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  struct point p;
  p.x = 1;
  p.y = 2;
  printf("add=%d\n", add_ints(2, 3));
  printf("scale=%.3f\n", scale(p, 2.0));
  printf("count=%d\n", get_count());
  printf("handle=%lld\n", (long long)handle_of(5));
  return 0;
}
"""

_C_ALLOC = r"""#include <stdio.h>
#include <string.h>
#include "edit_seed.h"
union box { struct rec r; double align; unsigned char b[sizeof(struct rec) + 16]; };
int main(void) {
  union box u;
  struct rec m;
  size_t i;
  unsigned long sum = 0;
  memset(u.b, 0xAB, sizeof u.b);
  fill_rec(&u.r, 7);
  for (i = 0; i < sizeof(struct rec); i++) sum = sum * 31u + u.b[i];
  printf("rec_bytes=%lu\n", sum);
  for (i = sizeof(struct rec); i < sizeof u.b; i++) {
    if (u.b[i] != 0xAB) { printf("overrun_at=%lu\n", (unsigned long)i); break; }
  }
  printf("id=%d weight=%.3f\n", u.r.id, u.r.weight);
  m = make_rec(9);
  printf("make_id=%d\n", m.id);
  return 0;
}
"""

_C_FIELD = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  g_counter = 41;
  printf("count=%d g=%d\n", get_count(), g_counter);
  return 0;
}
"""

_C_ENUM = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  printf("red=%d green=%d blue=%d\n", color_code(RED), color_code(GREEN), color_code(BLUE));
  return 0;
}
"""

_CXX_DERIVE = r"""#include <cstdio>
#include "edit_seed.h"
struct D : Shape { int area() const override { return 42; } };
int main() {
  Shape* s = new Shape();
  s->w = 7;
  std::printf("area=%d kind=%d\n", s->area(), s->kind());
  D d;
  d.w = 3;
  std::printf("lib_base=%d lib_derived=%d\n", shape_area(*s), shape_area(d));
  delete s;
  return 0;
}
"""

_CXX_MODERN = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  Tagged t{};
  t.v = 5;
  std::printf("tagged=%d twice=%d\n", tagged_v(t), twice(4));
  std::printf("mode=%d,%d\n", mode_code(mode::fast), mode_code(mode::slow));
  std::printf("clamp=%d\n", (int)clampv((short)-3));
  Buf<int> b{};
  std::printf("buf=%d\n", (int)(sizeof b.data / sizeof b.data[0]));
  return 0;
}
"""

_CXX_STDLIB = r"""#include <cstdio>
#include <string>
#include "edit_seed.h"
int main() {
  std::string g = greet("bob");
  std::printf("greet=%s len=%d add=%d\n", g.c_str(), name_len(g), add_ints(2, 3));
  return 0;
}
"""

# cxx_more: constructs, derives from and calls through every class, by the
# old header. A moved base subobject, a thunk offset or a vtable slot shows
# as a wrong value; a renamed or removed symbol as a load error.
_MORE_CLASSES = r"""#include <cstdio>
#include "edit_seed.h"
struct MyWidget : Widget { int get() const override { return 99; } };
int main() {
  std::printf("callback=%d\n", set_callback([] { return 7; }));
  callbacks::CallbackRecord consumer_callback{};
  consumer_callback.handler.call = +[] {};
  std::printf("callback-slot=%d\n", consumer_callback.handler.call != nullptr);
  LTC value; value.a = 42;
  std::printf("ltc=%d,%d,%d\n", ltc_get(value), ltc_ptr(&value), ltc_ref(value));
  Widget w(4);
  CO constructor(7);
  MyWidget mw;
  Gadget gd = 6L;
  Sealed s; s.s = 2;
  Calc c; c.field = 1; c.cache = 2;
  const Calc& cc = c;
  std::printf("widget=%d,%d gadget=%ld sealed=%d\n", w.get(), mw.get(), gd.g, s.get());
  std::printf("constructor=%d\n", constructor.v);
  std::printf("calc=%d,%d,%d,%d,%d,%d\n", c.m(1), c.n(1), c.r(), c.g(), cc.g(), c.safe());
  std::printf("ns=%d,%d tag=%d pick=%d\n", lib::f1(1), lib::f2(1), tagf(2), pick(5));
  std::printf("tone=%d,%d shade=%d\n", tone_code(T_LO), tone_code(T_HI), shade_code(shade::light));
  Eq e1{1}, e2{1};
  Cmp q{3};
  std::printf("eq=%d cmp=%d\n", (int)(e1 == e2), q.a);
  return 0;
}
"""

_MORE_HIER = r"""#include <cstdint>
#include <cstdio>
#include <type_traits>
#include "edit_seed.h"
struct ConsumerDerived : VAbs { int f() override { return 9; } };
int main() {
  ConsumerDerived implementer;
  std::printf("abstract-base=%d\n", implementer.f());
  static_assert(std::is_same<TpMember<int>::choice, void>::value, "primary default");
  static_assert(std::is_same<TpMember<int, void>::choice, void>::value, "explicit primary control");
  static_assert(TpMember<int*, void>::get(1) == 1, "specialized member default");
  static_assert(TpMember<int*, void>::get<int, 7>(1) == 7, "explicit member control");
  std::printf("typedef=%d\n", td_unary(7));
  RecordConfig config{};
  config.inherited = 31;
  const auto local_offset = reinterpret_cast<std::uintptr_t>(&config.local)
                          - reinterpret_cast<std::uintptr_t>(&config);
  std::printf("config=%u,%d\n", config.inherited, local_offset == config_local_offset());
  Derived d;
  Base b;
  Base* pb = &d;
  VD vd; vd.b = 1; vd.d = 2;
  VB* pvb = &vd;
  MI mi; mi.a = 3; mi.b = 4;
  B2* pb2 = &mi;
  Plain p; p.a = 5;
  std::printf("poly=%d,%d vb=%d,%d\n", pb->m(), b.m(), pvb->b, vd.d);
  std::printf("mi=%d,%d,%d plain=%d sz=%d\n", pb2->f2(), pb2->b, mi.f1(), p.get(),
              (int)sizeof(MI));
  return 0;
}
"""

_C_SHAPES = {"call": _C_CALL, "alloc": _C_ALLOC, "field": _C_FIELD, "enum": _C_ENUM}

# c_elf: every exported function and object, by the old header. A versioned
# or retyped symbol, a moved TLS slot or a resized object shows as a load
# error or a different value.
_ELF_CALL = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  int v = 6;
  union num u;
  struct flags fl;
  struct buf b;
  struct ctx c;
  u.i = 21;
  fl.a = 1; fl.b = 2; fl.c = 3;
  b.n = 4; b.d[0] = 0;
  c.a = 8; c.b = 9;
  printf("vget=%d wget=%d soft=%d vsum=%d vfmt=%d\n", vget(2), wget(2), soft(1), vsum(3), vfmt(2, 9));
  printf("pread=%d pref=%d num=%d flags=%d\n", pread_int(&v), *pref(), num_i(u), flags_b(&fl));
  printf("buf=%d ctx=%d level=%d,%d counted=%d old=%d\n", buf_n(&b), ctx_a(&c),
         level_code(LOW), level_code(MID), (int)counted(4), old_api(0, 3));
  return 0;
}
"""

_ELF_DATA = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  g_obj += 1;
  g_al += 2;
  printf("obj=%d al=%d tls=%d slot=%d\n", g_obj, g_al, tls_get(), t_slot);
  /* g_k is referenced (its removal must fail the load) but not printed: a
     changed value is the edit's meaning, not a break. */
  volatile int k = g_k;
  (void)k;
  printf("tab=%d,%d banner=%s limit=%d\n", g_tab[0], g_tab[3], banner, EDIT_LIMIT);
  return 0;
}
"""

# c_elf: the roles the symbols-taxonomy operators edit (qualifiers, conventions,
# contracts, va_list, tags, renamed entry points, a reserved-name table).
_ELF_SYMBOLS = r"""#include <stdio.h>
#include <stdarg.h>
#include "edit_seed.h"
static int via_vlog2(const char *fmt, ...) {
  va_list ap;
  int r;
  va_start(ap, fmt);
  r = vlog2(fmt, ap);
  va_end(ap);
  return r;
}
int main(void) {
  int v = 5;
  char c = 'q';
  const int **pp = cpp();
  printf("cref=%d cpp=%d cread=%d msf=%d\n", *cref(), **pp, cread(&v), msf(3, 4));
  printf("put=%d dupc=%c vlog=%d vlog2=%d\n", put(&c), *dupc(&c), vlog("a", 0),
         via_vlog2("b", 7));
  printf("tag=%d,%d init=%d run=%d table=%d,%d\n", widget_tag(WIDGET_A),
         widget_tag(WIDGET_B), r_init(), r_run(4), _lib_table[0], _lib_table[3]);
  return 0;
}
"""

_ALT_CALL = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  char dst[64];
  struct pair2 p = mkpair(5);
  printf("fast=%d envq=%d rnd=%d chk=%d\n", fast(2), envq(3), rnd(4), chk_copy(dst, "edit", 5));
  printf("v1=%d,%d,%d pair=%ld,%ld\n", api_v1_open(1), api_v1_read(1), api_v1_close(1), p.a, p.b);
  printf("ld=%.3f int=%d,%d,%d when=%lld\n", (double)ld_half(3.0L), (int)iscale(2),
         (int)ishift(3), (int)imix(5, 6), (long long)when_next((time_t)41));
  printf("inl=%d huse=%d helper=%d\n", hscale(2, 3), huse(4), edit_internal_helper(9));
  return 0;
}
"""

# cxx_sycl: the host overloads, which every build keeps.
_SQ_CALL = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  float v[2] = {1, 2};
  std::printf("compute=%d train=%d\n", sq_compute(v, 2), sq_train(v, 3));
  return 0;
}
"""

# c_sycl_rt: the library's own call. Its runtime siblings are an inventory a
# device consumer would load; this host consumer only shows the library
# itself still links and runs.
_SY_CALL = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  printf("offload=%d\n", sy_offload(41));
  return 0;
}
"""

# cxx_more: the roles the symbols-taxonomy operators edit.
_MORE_SYMBOLS = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  std::printf("thrower=%d inl=%d\n", thrower(3), inl_add(2, 5));
  return 0;
}
"""

# Names the other clients of cxx_more leave out: two typedefs that functions
# take, a handle read as what it points to, an override, exported objects, and
# a class with a private static member.
_MORE_ALIASES = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  TdS s = 3;
  TdR t = 4;
  std::printf("typedefs=%d,%d\n", tds_use(s), tdr_use(t));
  khandle handle = kh_new();
  KHC* object = kh_new();
  std::printf("handles=%d,%d\n", handle != nullptr, object != nullptr);
  ODer derived;
  OBase* base = &derived;
  std::printf("override=%d,%d\n", derived.h(), base->h());
  std::printf("objects=%d,%d,%d,%lld\n", g_vinl + vinl_get(), g_vweak,
              (int)g_vsame, (long long)g_vshr);
  Cfg cfg;
  std::printf("config=%d\n", cfg.sum());
  return 0;
}
"""

_ALT_DATA = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  g_alt += 1;
  printf("alt=%d tie=%d,%d\n", g_alt, t_ie, tie_get());
  return 0;
}
"""

_XA_CALL = r"""#include <cstdio>
#include <string>
#include "edit_seed.h"
int main() {
  std::string h("hello");
  Tv t;
  t.a = 4;
  lib::Holder ho;
  ho.impl.a = 2;
  ho.x = 3;
  std::printf("uniq=%d,%d str=%d,%d,%s,%s,%d,%s\n", uniq_bump(), uniq_bump(), s_len(h),
              s_first(h), s_up(h).c_str(), s_cat(h, h).c_str(), (int)s_empty(h),
              s_make(3).c_str());
  std::printf("tv=%d holder=%d clamp=%d chars=%d\n", tv_get(t), holder_get(&ho),
              demo::clampi(9, 0, 5), count_chars("edit"));
  int iv[3] = {1, 2, 3};
  float fv[2] = {1.5f, 2.0f};
  std::printf("walk=%d,%.1f\n", lib::sum_range(iv, iv + 3), (double)lib::sum_range(fv, fv + 2));
  int *p = new int(7);
  std::printf("new=%d\n", *p);
  delete p;
  return 0;
}
"""

_SRC_CALL = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  auto empty = src_wrap({});
  if (empty) {
    try { (void)empty(); }
    catch (const std::bad_function_call&) { std::puts("empty=throws"); }
  } else {
    std::puts("empty=skipped");
  }
  std::printf("nonempty=%d\n", src_wrap([] { return 11; })());
  SrcLeft l;
  std::printf("take=%d twice=%d scale=%d limit=%d\n", src_take(1), src_twice(3),
              src_scale(5), SRC_LIMIT);
  std::printf("entry=%d dispatch=%d count=%d more=%d\n", src_entry(2), src_dispatch(&l),
              src_count("edit"), src_more(1));
  return 0;
}
"""

_TREE_CALL = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  TreeHolder h;
  h.in.a = 1;
  h.n = 2;
  TreePair p;
  p.a = 3;
  std::printf("holder=%d pair=%d,%d count=%d\n", tree_holder_n(&h), tree_pair_a(&p),
              tree_pair_b(&p), tree_count(4));
  return 0;
}
"""

# cxx_tmpl: the public instantiation Box<W> (its members are defined only in
# the library, so the program links them from there) and the free function.
_TMPL_CALL = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  Box<W> b;
  std::printf("f=%d count=%d\n", b.f(), tm_count(4));
  return 0;
}
"""

_TMPL_INLINE = r"""#include "edit_seed.h"
int main() { return ReachApi<int>{}.run(7) == 9 ? 0 : 1; }
"""

_LIFETIME_DESTRUCTION = r"""#include "edit_seed.h"
int main() {
  LifeDerived base;
  LifeValue value;
  return 0;
}
"""

# c_opaque: the handle lifecycle (create, use, free) and the free functions,
# as separate shapes so a removed f breaks only the shape that calls it.
_OPQ_HANDLE = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  int i, total = 0;
  for (i = 0; i < 64; i++) {
    S *s = s_new(i, 2 * i + 1);
    total += s_sum(s);
    s_free(s);
  }
  printf("total=%d g=%d\n", total, opq_g(3));
  return 0;
}
"""

_OPQ_CALL = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  printf("f=%d g=%d\n", opq_f(4), opq_g(4));
  return 0;
}
"""

# c_byval: the client owns S (stack storage, by-value passing).
_BV_VALUE = r"""#include <stdio.h>
#include <string.h>
#include "edit_seed.h"
union box { struct S s; unsigned char b[sizeof(struct S) + 16]; };
int main(void) {
  union box u;
  size_t i;
  memset(u.b, 0xAB, sizeof u.b);
  s_init(&u.s, 1, 2);
  for (i = sizeof(struct S); i < sizeof u.b; i++) {
    if (u.b[i] != 0xAB) { printf("overrun_at=%lu\n", (unsigned long)i); break; }
  }
  printf("sum=%d a=%d b=%d g=%d\n", s_sum(u.s), u.s.a, u.s.b, bv_g(3));
  return 0;
}
"""

_BV_CALL = r"""#include <stdio.h>
#include "edit_seed.h"
int main(void) {
  printf("f=%d g=%d\n", bv_f(4), bv_g(4));
  return 0;
}
"""

# cxx_dialect: one shape per function, so a renamed symbol breaks only the
# shape that references it and ``keep`` stays a control.
_DL_CB = r"""#include <cstdio>
#include "edit_seed.h"
static int hits;
static void cb() noexcept { ++hits; }
int main() {
  dl_register(cb);
  std::printf("hits=%d\n", hits);
  return 0;
}
"""

_DL_U8 = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  std::printf("take=%d\n", dl_take(u8"x"[0]));
  return 0;
}
"""

_DL_KEEP = r"""#include <cstdio>
#include "edit_seed.h"
int main() {
  std::printf("keep=%d\n", dl_keep(4));
  return 0;
}
"""

CONSUMERS: dict[str, dict[str, str]] = {
    "cxx_linux_map": {
        key: '#include "edit_seed.h"\n#include <cstdio>\nint main() {\n'
        + body
        + "\n}\n"
        for key, body in MAP_CLIENTS.items()
    },
    "c_core": dict(_C_SHAPES),
    "cxx_classes": {**_C_SHAPES, "derive": _CXX_DERIVE, "modern": _CXX_MODERN},
    "cxx_stdlib": {"stdlib": _CXX_STDLIB},
    "c_elf": {"call": _ELF_CALL, "data": _ELF_DATA, "symbols": _ELF_SYMBOLS},
    "c_elf_alt": {"call": _ALT_CALL, "data": _ALT_DATA},
    "cxx_more": {
        "classes": _MORE_CLASSES,
        "hier": _MORE_HIER,
        "symbols": _MORE_SYMBOLS,
        "aliases": _MORE_ALIASES,
    },
    "cxx_sycl": {"call": _SQ_CALL},
    "cxx_alt": {"call": _XA_CALL},
    "c_opaque": {"handle": _OPQ_HANDLE, "call": _OPQ_CALL},
    "c_byval": {"value": _BV_VALUE, "call": _BV_CALL},
    # c_layout: fill every fixture through the library, read it back by value
    # with the old header's layout (model/fragments).
    "c_layout": {"layout": consumer_text(LAYOUT_FIXTURES)},
    "cxx_src": {"call": _SRC_CALL},
    "cxx_tree": {"call": _TREE_CALL},
    "cxx_dialect": {"callback": _DL_CB, "char": _DL_U8, "keep": _DL_KEEP},
    "c_sycl_rt": {"call": _SY_CALL},
    "cxx_tmpl": {
        "call": _TMPL_CALL,
        "inline": _TMPL_INLINE,
    },
    "cxx_lifetime": {"destruction": _LIFETIME_DESTRUCTION},
    "cxx_names": dict(NAME_CLIENTS),
    **BINARY_FACT_CLIENTS,
    # One program per family, one output line per fixture.
    **{family.seed: {"uses": family.client} for family in API_FAMILIES},
}
