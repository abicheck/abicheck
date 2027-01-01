"""Newer and rarer language constructs a public header can use.

``cxx_language`` and ``c_language`` hold the edits the first survey's
libraries did not make and a header can: immediate functions, constraints,
conditional ``explicit``, literal operators, explicit object parameters,
coroutine types, assembler names, and what a header file itself offers (the
headers it includes, what it hides behind a macro, what it asserts). The
matching proofs are ``AbiLean.ApiBasis.Language``."""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Family, Fixture

_CXX17 = 201703
_CXX20 = 202002
#: What GCC 13 says for ``-std=c++23``, and CastXML when it stands in for it.
_CXX23 = 202100

_CORO = """#include <coroutine>
struct LaTask {
  struct promise_type {
    int value;
    LaTask get_return_object() {
      return LaTask{std::coroutine_handle<promise_type>::from_promise(*this)};
    }
    std::suspend_always initial_suspend() noexcept { return {}; }
    std::suspend_always final_suspend() noexcept { return {}; }
    void return_value(int v) { value = v; }
    void unhandled_exception() {}
  };
  std::coroutine_handle<promise_type> handle;
};
int la_finish(LaTask task);"""

_EVENT = """#include <coroutine>
struct LaEvent {
  bool await_ready() const noexcept { return true; }
  void await_suspend(std::coroutine_handle<>) const noexcept {}
  int await_resume() const noexcept { return 6; }
};"""

FIXTURES: dict[str, Fixture] = {
    # -- how a function may be evaluated and what it is
    "area": Fixture(
        "inline_function",
        "constexpr int la_area(int side) { return side * side; }",
        "int side = 3; r += la_area(side);",
        since=_CXX20,
    ),
    "flag": Fixture(
        "inline_function",
        "consteval int la_flag(int bit) { return 1 << bit; }",
        "r += la_flag(2);",
        since=_CXX20,
    ),
    "clamp": Fixture(
        "inline_function",
        "inline int la_clamp(int v) { return v > 9 ? 9 : v; }",
        "int (*f)(int) = la_clamp; r += f(12);",
        since=_CXX17,
    ),
    "ratio": Fixture(
        "inline_function",
        "inline auto la_ratio(int v) { return v / 2; }",
        "r += (int)(la_ratio(7) * 2);",
        since=201402,
    ),
    "legacy": Fixture(
        "inline_function",
        "inline int la_legacy(int v) { return v + 4; }",
        "r += la_legacy(1);",
    ),
    # -- constraints
    "lane": Fixture(
        "concept",
        "template <class T> struct LaLane { T v; int width() const { return 8; } };",
        "LaLane<char> x = {1}; r += x.width();",
        since=_CXX20,
    ),
    "track": Fixture(
        "concept",
        "template <class T> struct LaTrack { T v; "
        "int gauge() const requires (sizeof(T) <= 4) { return 3; } };",
        "LaTrack<int> x = {1}; r += x.gauge();",
        since=_CXX20,
    ),
    "slot": Fixture(
        "concept",
        "template <class T> struct LaSlot { T v; };",
        "LaSlot<char> x = {5}; r += x.v;",
        since=_CXX20,
    ),
    "bounded": Fixture(
        "template",
        "template <class T> struct LaBounded { T v; };",
        "LaBounded<char> x = {5}; r += x.v;",
    ),
    "checked": Fixture(
        "template",
        "template <class T> struct LaChecked { "
        'static_assert(sizeof(T) <= 8, "too large"); T v; };',
        "LaChecked<char> x = {5}; r += x.v;",
    ),
    # -- special members and operators
    "ticket": Fixture(
        "special_member",
        "struct LaTicket { explicit LaTicket(int v) : id(v) {} "
        "LaTicket(const LaTicket &) = delete; int id; };\nLaTicket la_issue(int v);",
        "r += la_issue(4).id;",
        "LaTicket la_issue(int v) { return LaTicket(v); }",
        since=_CXX17,
    ),
    "port": Fixture(
        "method",
        "struct LaPort { int base; int open(int v); int open(double v) = delete; };",
        "LaPort p = {1}; r += p.open(3);",
        "int LaPort::open(int v) { return base + v; }",
    ),
    "span": Fixture(
        "special_member",
        "struct LaSpan { template <class T> explicit(sizeof(T) > 8) LaSpan(T v) "
        ": n((int)v) {} int n; };\ninline int la_len(LaSpan s) { return s.n; }",
        "r += la_len(4);",
        since=_CXX20,
    ),
    "metres": Fixture(
        "operator_function",
        'long long operator""_lam(unsigned long long v);',
        'r += (int)(5_lam + operator""_lam(5ULL));',
        'long long operator""_lam(unsigned long long v) { return (long long)v * 100; }',
    ),
    # -- names
    "mode": Fixture(
        "using_declaration",
        "enum class LaMode { slow = 1, fast = 2 };\n"
        "struct LaEngine { using enum LaMode; };",
        "r += (int)LaEngine::fast;",
        since=_CXX20,
    ),
    "tone": Fixture(
        "using_declaration",
        "enum class LaTone { low = 1, high = 2 };\nstruct LaHorn { int volume; };",
        "LaHorn h = {1}; r += h.volume + (int)LaTone::high;",
        since=_CXX20,
    ),
    "paint": Fixture(
        "using_declaration",
        "namespace la_paint { inline int la_gloss(int v) { return v + 1; } }",
        "r += la_paint::la_gloss(2);",
    ),
    # -- the symbol a declaration asks for
    "probe": Fixture(
        "attribute",
        "int la_probe(int v);",
        "r += la_probe(2);",
        "int la_probe(int v) { return v + 1; }",
    ),
    "cursor": Fixture(
        "method",
        "struct LaCursor { int at; int peek(int by) const; };",
        "LaCursor c = {3}; r += c.peek(1);",
        "int LaCursor::peek(int by) const { return at + by; }",
        since=_CXX23,
    ),
    "meter": Fixture(
        "variable",
        "extern thread_local constinit int la_meter;",
        "r += la_meter;",
        "thread_local constinit int la_meter = 5;",
        since=_CXX20,
    ),
    # -- an empty member that shares its storage
    "node": Fixture(
        "struct",
        "struct LaLess {};\nstruct LaNode { LaLess less; int key; };\n"
        "int la_key(const LaNode &n);",
        "LaNode n{}; n.key = 7; r += la_key(n);",
        "int la_key(const LaNode &n) { return n.key; }",
        since=_CXX20,
    ),
    # -- coroutine types
    "task": Fixture(
        "coroutine",
        _CORO,
        "r += la_finish(la_work());",
        "int la_finish(LaTask task) { task.handle.resume(); "
        "int v = task.handle.promise().value; task.handle.destroy(); return v; }",
        client_decl="LaTask la_work() { co_return 6; }",
        since=_CXX20,
    ),
    "event": Fixture(
        "coroutine",
        _EVENT,
        "r += la_wait();",
        client_decl="struct LaDone { struct promise_type { "
        "LaDone get_return_object() { return {}; } "
        "std::suspend_never initial_suspend() noexcept { return {}; } "
        "std::suspend_never final_suspend() noexcept { return {}; } "
        "void return_void() {} void unhandled_exception() {} }; };\n"
        "static LaDone la_run(int *out) { *out = co_await LaEvent{}; }\n"
        "static int la_wait() { int v = 0; la_run(&v); return v; }",
        since=_CXX20,
    ),
}


def _level_declaration(label: str) -> str:
    # asm names are literal linker names. Darwin C symbols use a leading
    # underscore, unlike the ELF labels in the original release.
    return (
        "#if defined(__APPLE__) && defined(__MACH__)\n"
        f'int lc_level(int v) __asm__("_{label}");\n'
        "#else\n"
        f'int lc_level(int v) __asm__("{label}");\n'
        "#endif"
    )


C_FIXTURES: dict[str, Fixture] = {
    "level": Fixture(
        "function",
        _level_declaration("lc_level_v1"),
        "r += lc_level(2);",
        "int lc_level(int v) { return v + 1; }",
    ),
    "packet": Fixture(
        "struct",
        "struct lc_packet { int used; char data[]; };\n"
        "void lc_clear(struct lc_packet *p);",
        "union { struct lc_packet p; char raw[32]; } b; "
        "char *end = b.raw + sizeof(struct lc_packet); *end = 7; "
        "lc_clear(&b.p); r += *end;",
        "#include <string.h>\n"
        "void lc_clear(struct lc_packet *p) { memset(p, 0, sizeof *p); }",
    ),
    "unit": Fixture(
        "typedef",
        "extern int lc_unit;\ntypedef __typeof__(lc_unit) lc_unit_t;\n"
        "lc_unit_t lc_twice(lc_unit_t v);",
        "lc_unit_t v = 3; r += (int)lc_twice(v);",
        "int lc_unit = 1;\nlc_unit_t lc_twice(lc_unit_t v) { return v * 2; }",
    ),
    "old": Fixture(
        "header_file",
        "typedef int lc_old_t;\nint lc_new(int v);",
        "lc_old_t v = 1; r += lc_new(v);",
        "int lc_new(int v) { return v + 2; }",
    ),
}


def _edit(
    name: str,
    cls: str,
    fixture: str,
    old: str,
    rebuilt: str,
    why: str,
    header: str | None,
    source: str | None = None,
    kinds: str = "",
    any_of: tuple[str, ...] = (),
    **more: object,
) -> ApiEdit:
    return ApiEdit(
        name,
        (cls,),
        fixture,
        old,
        rebuilt,
        why,
        header=header,
        source=source,
        kinds=tuple(kinds.split()),
        any_of=tuple(tuple(group.split()) for group in any_of),
        **more,  # type: ignore[arg-type]
    )


def _swap(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, (text, old)
    return text.replace(old, new)


def _header(name: str, old: str, new: str) -> str:
    return _swap(FIXTURES[name].header, old, new)


_OWN = "The client carries its own copy"

EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "function_became_consteval",
        "inline_function/consteval_added",
        "area",
        "keeps",
        "rejects",
        f"{_OWN}; a call of an immediate function is a constant expression "
        "([expr.const]), and the client's argument is a variable",
        "consteval int la_area(int side) { return side * side; }",
        kinds="FUNC_BECAME_CONSTEVAL",
    ),
    _edit(
        "function_lost_consteval",
        "inline_function/consteval_removed",
        "flag",
        "keeps",
        "accepts",
        "Every constant call stays one under constexpr",
        "constexpr int la_flag(int bit) { return 1 << bit; }",
    ),
    _edit(
        "function_became_object",
        "inline_function/became_function_object",
        "clamp",
        "keeps",
        "rejects",
        f"{_OWN}; the call still compiles, and an object converts to no "
        "function pointer",
        "struct LaClamp { int operator()(int v) const { return v > 9 ? 9 : v; } };\n"
        "inline constexpr LaClamp la_clamp{};",
    ),
    _edit(
        "function_deduces_another_type",
        "inline_function/deduced_result_changed",
        "ratio",
        "keeps",
        "differs",
        f"{_OWN}; the body decides the result type of a rebuilt call",
        "inline auto la_ratio(int v) { return v / 2.0; }",
        any_of=("FUNC_RETURN_CHANGED INLINE_BODY_CHANGED",),
    ),
    _edit(
        "declaration_behind_macro",
        "header_file/declaration_became_conditional",
        "legacy",
        "keeps",
        "rejects",
        f"{_OWN}; a client that does not define the macro sees no declaration",
        "#ifdef LA_ENABLE_LEGACY\ninline int la_legacy(int v) { return v + 4; }\n#endif",
    ),
    _edit(
        "member_constraint_added",
        "concept/member_constraint_added",
        "lane",
        "keeps",
        "rejects",
        f"{_OWN}; a member whose constraint fails is not viable for char",
        _header(
            "lane",
            "int width() const {",
            "int width() const requires (sizeof(T) >= 4) {",
        ),
    ),
    _edit(
        "member_constraint_removed",
        "concept/member_constraint_removed",
        "track",
        "keeps",
        "accepts",
        "Without its constraint the member is viable for more types; a client "
        "that asks whether LaTrack<long>().gauge() compiles gets another answer",
        _header("track", " requires (sizeof(T) <= 4)", ""),
        kinds="CONCEPT_CONSTRAINT_CHANGED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "class_constraint_added",
        "concept/constraint_added",
        "slot",
        "keeps",
        "rejects",
        f"{_OWN}; LaSlot<char> no longer satisfies the constraint",
        "template <class T> requires (sizeof(T) >= 4) struct LaSlot { T v; };",
    ),
    _edit(
        "class_static_assert_added",
        "template/static_assert_added",
        "bounded",
        "keeps",
        "rejects",
        f"{_OWN}; instantiating LaBounded<char> fails the assertion",
        "template <class T> struct LaBounded { "
        'static_assert(sizeof(T) >= 4, "too small"); T v; };',
        kinds="STATIC_ASSERT_CHANGED",
    ),
    _edit(
        "class_static_assert_removed",
        "template/static_assert_removed",
        "checked",
        "keeps",
        "accepts",
        "Every type the assertion allowed is still allowed",
        "template <class T> struct LaChecked { T v; };",
        kinds="STATIC_ASSERT_CHANGED",
    ),
    _edit(
        "copy_enabled_for_a_result",
        "special_member/copy_enabled",
        "ticket",
        "breaks",
        "accepts",
        "A class whose every copy and move constructor is deleted is non-trivial "
        "for calls (Itanium 1.1): it was returned in the caller's memory and now "
        "comes back in a register",
        "struct LaTicket { explicit LaTicket(int v) : id(v) {} "
        "LaTicket(const LaTicket &) = default; int id; };\nLaTicket la_issue(int v);",
        any_of=("VALUE_ABI_TRAIT_CHANGED STRUCT_RETURN_CONVENTION_CHANGED",),
        needs=("x86_64_calls",),
    ),
    _edit(
        "deleted_overload_defined",
        "method/undeleted",
        "port",
        "keeps",
        "accepts",
        "p.open(3) is an exact match for the other overload, as before",
        "struct LaPort { int base; int open(int v); int open(double v); };",
        "int LaPort::open(int v) { return base + v; }\n"
        "int LaPort::open(double v) { return base + (int)v; }",
    ),
    _edit(
        "using_directive_brought_in",
        "using_declaration/using_directive_added",
        "paint",
        "keeps",
        "accepts",
        "The qualified name stays; a client with a la_gloss of its own meets a "
        "second candidate",
        "namespace la_paint { inline int la_gloss(int v) { return v + 1; } }\n"
        "using namespace la_paint;",
    ),
    _edit(
        "ctor_explicit_condition_changed",
        "special_member/explicit_condition_changed",
        "span",
        "keeps",
        "rejects",
        f"{_OWN}; for int the constructor is now explicit, and an argument is "
        "copy-initialized",
        _header("span", "sizeof(T) > 8", "sizeof(T) > 2"),
    ),
    _edit(
        "literal_operator_added",
        "operator_function/literal_operator_added",
        "metres",
        "keeps",
        "accepts",
        "A new suffix; no old literal uses it",
        FIXTURES["metres"].header
        + '\nlong long operator""_lakm(unsigned long long v);',
        FIXTURES["metres"].source + '\nlong long operator""_lakm(unsigned long long v) '
        "{ return (long long)v * 1000; }",
        kinds="FUNC_ADDED",
    ),
    _edit(
        "literal_operator_removed",
        "operator_function/literal_operator_removed",
        "metres",
        "breaks",
        "rejects",
        'The client\'s literal calls operator""_lam, which the library exported',
        "",
        "",
        kinds="FUNC_REMOVED",
    ),
    _edit(
        "using_enum_removed",
        "using_declaration/using_enum_removed",
        "mode",
        "keeps",
        "rejects",
        "LaEngine::fast names nothing",
        _header("mode", " using enum LaMode;", ""),
    ),
    _edit(
        "using_enum_added",
        "using_declaration/using_enum_added",
        "tone",
        "keeps",
        "accepts",
        "Two more names in the class; no layout, no symbol",
        _header("tone", "{ int volume; }", "{ using enum LaTone; int volume; }"),
    ),
    _edit(
        "function_abi_tag_added",
        "attribute/abi_tag_change",
        "probe",
        "breaks",
        "accepts",
        "The tag is part of the mangled name (Itanium 5.1.4: B <source-name>)",
        '[[gnu::abi_tag("v2")]] int la_probe(int v);',
        any_of=("ABI_TAG_CHANGED FUNC_REMOVED",),
    ),
    _edit(
        "method_object_parameter_explicit",
        "method/object_parameter_explicit",
        "cursor",
        "breaks",
        "accepts",
        "An explicit object member function is mangled with H and no K "
        "(Itanium 5.1.4); the call is spelled the same",
        "struct LaCursor { int at; int peek(this const LaCursor &self, int by); };",
        "int LaCursor::peek(this const LaCursor &self, int by) "
        "{ return self.at + by; }",
        kinds="FUNC_REMOVED",
        syntax=("explicit_object_parameter",),
    ),
    _edit(
        "constinit_dropped_from_tls",
        "variable/tls_initialization_change",
        "meter",
        "breaks",
        "accepts",
        "constinit tells a client that no initializer runs, so it reads the "
        "object directly and finds 0; a rebuilt one calls the wrapper first "
        "(Itanium 2.8)",
        "extern thread_local int la_meter;",
        "static int la_start() { return 5; }\nthread_local int la_meter = la_start();",
        kinds="TLS_CONSTANT_INITIALIZATION_LOST",
    ),
    _edit(
        "empty_member_shares_storage",
        "struct/no_unique_address_change",
        "node",
        "breaks",
        "accepts",
        "The empty member takes no storage of its own, so key moves to 0",
        _header("node", "LaLess less;", "[[no_unique_address]] LaLess less;"),
        kinds="TYPE_SIZE_CHANGED",
    ),
    _edit(
        "coroutine_promise_grew",
        "coroutine/promise_layout_changed",
        "task",
        "breaks",
        "accepts",
        "The client's frame holds the promise it was built with, and the "
        "library reads value at the new offset",
        _swap(
            _CORO, "    int value;\n", "    void *owner = nullptr;\n    int value;\n"
        ),
        any_of=("TYPE_SIZE_CHANGED TYPE_FIELD_OFFSET_CHANGED",),
    ),
    _edit(
        "coroutine_result_retyped",
        "coroutine/promise_interface_changed",
        "task",
        "keeps",
        "rejects",
        "co_return 6 calls return_value(int), which the new promise lacks",
        _swap(
            _CORO,
            "    void return_value(int v) { value = v; }\n",
            "    void return_value(const char *v) { value = v[0]; }\n",
        ),
    ),
    _edit(
        "awaiter_result_changed",
        "coroutine/awaiter_changed",
        "event",
        "keeps",
        "rejects",
        f"{_OWN}; the client stores the awaited int, and there is none",
        _swap(
            _EVENT,
            "int await_resume() const noexcept { return 6; }",
            "void await_resume() const noexcept {}",
        ),
    ),
)

C_EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "asm_name_changed",
        "function/asm_label_change",
        "level",
        "breaks",
        "accepts",
        "The label is the symbol the client imports",
        _level_declaration("lc_level_v2"),
        any_of=("FUNC_REMOVED FUNC_LIKELY_RENAMED FUNC_REMOVED_ELF_ONLY",),
    ),
    _edit(
        "flexible_array_became_one",
        "struct/flexible_array_change",
        "packet",
        "breaks",
        "accepts",
        "One element is storage: sizeof grows from 4 to 8, and the library "
        "clears what the client placed after the header",
        "struct lc_packet { int used; char data[1]; };\n"
        "void lc_clear(struct lc_packet *p);",
        kinds="TYPE_SIZE_CHANGED",
    ),
    _edit(
        "typeof_operand_retyped",
        "typedef/operand_type_changed",
        "unit",
        "breaks",
        "accepts",
        "The typedef follows the object it is written with: lc_twice now takes "
        "and returns a double in xmm0",
        "extern double lc_unit;\ntypedef __typeof__(lc_unit) lc_unit_t;\n"
        "lc_unit_t lc_twice(lc_unit_t v);",
        "double lc_unit = 1;\nlc_unit_t lc_twice(lc_unit_t v) { return v * 2; }",
        kinds="TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "c_declaration_behind_macro",
        "header_file/declaration_became_conditional",
        "old",
        "keeps",
        "rejects",
        "A client that does not define the macro sees no lc_old_t",
        "#ifdef LC_ENABLE_OLD\ntypedef int lc_old_t;\n#endif\nint lc_new(int v);",
    ),
)

# The files of an installed header tree. ``edit_seed.h`` is the one a client and
# the checker name; the others lie beside it.
FILE_FIXTURES: dict[str, Fixture] = {
    "text": Fixture(
        "header_file",
        '#include "lh_text.h"\nlh_text_t lh_name(int v);',
        "lh_text_t t = lh_name(1); r += t[0];",
        'lh_text_t lh_name(int v) { return v ? "a" : "b"; }',
        client_decl='#include "lh_text.h"',
        file="lh_text.h",
        file_text="#ifndef LH_TEXT_H\n#define LH_TEXT_H\n"
        "typedef const char *lh_text_t;\n#endif",
    ),
    "units": Fixture(
        "header_file",
        '#include "lh_units.h"\nint lh_walk(int v);',
        "lh_metres_t m = 3; r += lh_walk((int)m);",
        "int lh_walk(int v) { return v * 2; }",
        file="lh_units.h",
        file_text="#ifndef LH_UNITS_H\n#define LH_UNITS_H\n"
        "typedef double lh_metres_t;\n#endif",
    ),
    "shapes": Fixture(
        "header_file",
        "int lh_edges(int v);",
        "r += lh_edges(4) + LH_SQUARE;",
        "int lh_edges(int v) { return v; }",
        client_decl='#include "lh_shapes.h"',
        file="lh_shapes.h",
        file_text="#ifndef LH_SHAPES_H\n#define LH_SHAPES_H\n#define LH_SQUARE 4\n#endif",
    ),
    "color": Fixture(
        "header_file",
        "int lh_shade(int v);",
        "r += lh_shade(4);",
        "int lh_shade(int v) { return v + 3; }",
        file="lh_color.h",
    ),
}

FILE_EDITS: tuple[ApiEdit, ...] = (
    ApiEdit(
        "header_merged_into_another",
        ("header_file/header_removed",),
        "text",
        "keeps",
        "rejects",
        "Every declaration is still there; the client names a file that is not",
        header="typedef const char *lh_text_t;\nlh_text_t lh_name(int v);",
        file_text="",
        kinds=("PUBLIC_HEADER_REMOVED",),
    ),
    ApiEdit(
        "own_include_dropped",
        ("header_file/include_removed",),
        "units",
        "keeps",
        "rejects",
        "lh_units.h is still installed and edit_seed.h no longer brings it",
        header="int lh_walk(int v);",
        kinds=("PUBLIC_INCLUDE_REMOVED",),
    ),
    ApiEdit(
        "own_include_added",
        ("header_file/include_added",),
        "shapes",
        "keeps",
        "accepts",
        "The client gets more names and included that file already",
        header='#include "lh_shapes.h"\nint lh_edges(int v);',
    ),
    ApiEdit(
        "header_added_beside",
        ("header_file/header_added",),
        "color",
        "keeps",
        "accepts",
        "No client of the old release names the new file",
        header='#include "lh_color.h"\nint lh_shade(int v);',
        file_text="#ifndef LH_COLOR_H\n#define LH_COLOR_H\n"
        "typedef int lh_color_t;\n#endif",
        kinds=("PUBLIC_HEADER_ADDED",),
    ),
)

FAMILIES: tuple[Family, ...] = (
    Family("c_header_files", "lh", "c", FILE_FIXTURES, FILE_EDITS),
    Family("cxx_language", "la", "c++", FIXTURES, EDITS),
    Family("c_language", "lc", "c", C_FIXTURES, C_EDITS),
)
