"""Declaration pairs the Lean model of the API basis must judge as compilers do.

An edit of ``abiforge.model.api_basis`` shows one instance of its class. The
rules behind the row (which bases lend their tail padding, which vtables a
derived class copies, which overload a call picks) hold for many more
declarations, and a model can get a row right for the wrong reason. Each
``Witness`` here is a small library pair and a client. Lean computes its two
outcomes from the declarations (``formal/lean/AbiLean/ApiBasis/Witnesses.lean``,
exported to ``formal/fixtures/api_witnesses.csv``) and
``abiforge.run.api_witnesses`` measures them with gcc and clang.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

__all__ = ["WITNESSES", "Witness"]


@dataclass(frozen=True)
class Witness:
    """Two releases of one library and a client that uses the edited entity."""

    name: str
    #: The header and the library's definitions, each ``(old, new)``.
    header: tuple[str, str]
    source: tuple[str, str]
    #: Statements of ``main`` that add to ``r``, which it prints.
    client: str
    client_decl: str = ""
    #: The standard both sides and the client are compiled with.
    std: str = "c++17"
    #: Linker version script of each release; empty: none.
    script: tuple[str, str] = ("", "")


def _edit(
    name: str,
    header: str,
    source: str,
    client: str,
    *pairs: tuple[str, str],
    client_decl: str = "",
    add: tuple[str, str] = ("", ""),
) -> Witness:
    """*header* and *source* with every ``(old, new)`` of *pairs* applied, and
    *add* appended to them, as the new release."""
    after = [header, source]
    for old, new in pairs:
        if old not in header + source:
            raise ValueError(f"{name}: no {old!r}")
        after = [text.replace(old, new) for text in after]
    return Witness(
        name,
        (header, after[0] + add[0]),
        (source, after[1] + add[1]),
        client,
        client_decl,
    )


# --- which base lends its tail padding (Itanium C++ ABI, "POD for layout") ---


def _base(name: str, body: str, definition: str = "") -> Witness:
    """``Base`` ends in four padding bytes; *body* decides whether ``c`` of the
    derived class may use them."""
    return _edit(
        f"base_{name}",
        "struct Base { long a; int b; };\n"
        "struct Derived : Base { int c; };\nvoid fill(Derived *d);",
        "void fill(Derived *d) { d->c = 7; }",
        "Derived d; fill(&d); r = d.c;",
        ("int b; };", body + " };"),
        add=("", "\n" + definition),
    )


def _member(name: str, old: str, new: str, value: str) -> Witness:
    """The same for an object the library hands out, *value* its new value."""
    return _edit(
        f"base_member_{name}",
        "struct Base { long a; int b; };\n"
        "struct Derived : Base { int c; };\nDerived *get();",
        "static long place = 5;\nstatic Derived d = {{place, 1}, 7};\n"
        "Derived *get() { return &d; }",
        "r = get()->c;",
        (old, new),
        ("{{place, 1}, 7}", value),
    )


_PADDING = (
    _base("declares_destructor", "int b; ~Base();", "Base::~Base() {}"),
    _base("defaults_destructor", "int b; ~Base() = default;"),
    _base(
        "declares_copy_assignment",
        "int b; Base &operator=(const Base &o);",
        "Base &Base::operator=(const Base &) { return *this; }",
    ),
    _base(
        "defaults_copy_assignment", "int b; Base &operator=(const Base &) = default;"
    ),
    _base(
        "declares_move_assignment",
        "int b; Base &operator=(Base &&o);",
        "Base &Base::operator=(Base &&) { return *this; }",
    ),
    _base("declares_constructor", "int b; Base();", "Base::Base() {}"),
    _base("defaults_constructor", "int b; Base() = default;"),
    _base("member_became_private", "private: int b;"),
    _base("member_became_protected", "protected: int b;"),
    _base("declares_method", "int b; int sum();", "int Base::sum() { return b; }"),
    _member("became_reference", "long a;", "long &a;", "{{place, 1}, 7}"),
    _member("initialized", "int b;", "int b = 1;", "{{1}, 7}"),
)

# --- what a deriving client copies ------------------------------------------

_WORK = (
    "struct Part { virtual ~Part(); int part; };\n"
    "struct Maker { virtual ~Maker(); virtual int make(int v); };\n"
    "struct Work : Maker, Part { Work(); virtual int load(int v); };\n"
    "int run(Work *w);"
)
_WORK_SOURCE = (
    "Part::~Part() {}\nMaker::~Maker() {}\nint Maker::make(int v) { return v; }\n"
    "Work::Work() {}\nint Work::load(int v) { return v; }\n"
    "int run(Work *w) { return w->load(2); }"
)
_MINE = "struct Mine : Work { int load(int v) override { return 7 * v; } };"
_PAINT = "\nint Part::paint(int v) { return v; }"
_CALL_PAINT = (
    "{ return w->load(2); }",
    "{ Part *p = w; return w->load(2) + p->paint(1) - 1; }",
)
_DEEP = (
    _WORK.replace(
        "int run(Work *w);", "struct Deep : Work { Deep(); int d; };\nint run(Work *w);"
    ),
    _WORK_SOURCE + "\nDeep::Deep() {}",
)
_TWO = (
    "struct M { virtual int m(int v); };\n"
    "struct A { virtual int f(int v); };\nstruct B { virtual int f(int v); };\n"
    "struct C : M, A, B { C(); };\nint run(C *c);",
    "int M::m(int v) { return v; }\nint A::f(int v) { return 3 * v; }\n"
    "int B::f(int v) { return v; }\nC::C() {}\n"
    "int run(C *c) { A *a = c; B *b = c; return a->f(1) + 10 * b->f(1); }",
)

_TABLES = (
    _edit(
        "second_base_virtual_appended",
        _WORK,
        _WORK_SOURCE,
        "Mine m; r = run(&m);",
        ("virtual ~Part();", "virtual ~Part(); virtual int paint(int v);"),
        _CALL_PAINT,
        client_decl=_MINE,
        add=("", _PAINT),
    ),
    _edit(
        "second_base_virtual_inserted",
        _WORK.replace("~Part();", "~Part(); virtual int paint(int v);"),
        _WORK_SOURCE.replace(*_CALL_PAINT) + _PAINT,
        "Mine m; r = run(&m);",
        ("virtual int paint", "virtual int ink(int v); virtual int paint"),
        client_decl=_MINE,
        add=("", "\nint Part::ink(int v) { return 5 * v; }"),
    ),
    _edit(
        "inherited_second_base_virtual_appended",
        *_DEEP,
        "Mine m; r = run(&m);",
        ("virtual ~Part();", "virtual ~Part(); virtual int paint(int v);"),
        _CALL_PAINT,
        client_decl=_MINE.replace(": Work", ": Deep"),
        add=("", _PAINT),
    ),
    _edit(
        "second_bases_swapped",
        *_TWO,
        "Mine m; r = run(&m);",
        ("C : M, A, B", "C : M, B, A"),
        client_decl="struct Mine : C { int m(int v) override { return v; } };",
    ),
)

# --- what is behind a virtual base -------------------------------------------


def _virtual(
    name: str, client: str, *pairs: tuple[str, str], bases: str = "virtual Base"
) -> Witness:
    """*client* reads an object of the library through its virtual base."""
    return _edit(
        f"virtual_base_{name}",
        "struct Zone { int zone; };\nstruct Root { int root; };\n"
        "struct Base : Root { int b; int c; };\n"
        f"struct Job : {bases} {{ int a; Job(); }};\nJob *get();",
        "Job::Job() { zones(this); root = 2; b = 3; c = 4; a = 5; }\n"
        "Job *get() { return new Job(); }",
        client,
        *pairs,
    )


_ZONES = (
    "static void zones(void *) {}\n",
    "static void zones(Zone *z) { z->zone = 9; }\n",
)


def _zoned(w: Witness, new: int) -> Witness:
    """Set the member of ``Zone`` in the releases that have it."""
    return replace(w, source=(_ZONES[0] + w.source[0], _ZONES[new] + w.source[1]))


_ROOT = (
    "struct Root { virtual int f(int v); int root; };\n"
    "struct Left : virtual Root { int left; };\n"
    "struct Job : Left, virtual Root { int a; };\nJob *get();",
    "int Root::f(int v) { return 3 * v; }\nJob *get() { return new Job(); }",
)

_VIRTUAL_BASES = (
    _zoned(
        _virtual("member_moved", "r = get()->b;", ("int b; int c;", "int c; int b;")),
        0,
    ),
    _zoned(
        _virtual(
            "of_base_moved",
            "Root *b = get(); r = b->root;",
            ("Base : Root", "Base : Zone, Root"),
        ),
        1,
    ),
    _zoned(
        _virtual(
            "of_base_kept", "Root *b = get(); r = b->root;", ("int c;", "int c; int d;")
        ),
        0,
    ),
    _zoned(
        _virtual(
            "added_before",
            "Base *b = get(); r = b->root;",
            ("Job : virtual Base", "Job : virtual Zone, virtual Base"),
        ),
        1,
    ),
    _zoned(
        _virtual(
            "added_behind",
            "Base *b = get(); r = b->root;",
            ("Job : virtual Base", "Job : virtual Base, virtual Zone"),
        ),
        1,
    ),
    _edit(
        "virtual_bases_swapped",
        "struct Zone { int zone; };\nstruct Root { int root; };\n"
        "struct Job : virtual Zone, virtual Root { int a; Job(); };\nint run(Job *j);",
        "Job::Job() { zone = 9; root = 2; a = 5; }\n"
        "int run(Job *j) { return j->zone + 10 * j->root; }",
        "Mine m; m.root = 4; r = run(&m);",
        ("virtual Zone, virtual Root", "virtual Root, virtual Zone"),
        client_decl="struct Mine : Job {};",
    ),
    _edit(
        "virtual_base_function_overridden",
        *_ROOT,
        "r = get()->f(1);",
        ("int left;", "int f(int v) override; int left;"),
        add=("", "\nint Left::f(int v) { return 3 * v; }"),
    ),
)

# --- which definitions a client that only makes an object needs --------------


def _hidden(name: str, header: str, source: str) -> Witness:
    """``Root`` is no longer exported; the client only makes a ``Job``."""
    return _edit(
        f"{name}_hidden",
        header,
        source,
        "Job j; j.a = 1; r = j.a;",
        ("struct Root {", 'struct __attribute__((visibility("hidden"))) Root {'),
    )


_PLUG = "struct Plug { int a; int stop(int v); };"

_DEFINITIONS = (
    _edit(
        "base_destructor_became_pure",
        "struct Root { virtual int f(int v); virtual ~Root(); };\n"
        "struct Job : Root { int a; };",
        "int Root::f(int v) { return v; }\nRoot::~Root() {}",
        "Job j; j.a = 1; r = j.a;",
        ("virtual ~Root();", "virtual ~Root() = 0;"),
    ),
    _hidden(
        "virtual_base_destructor",
        "struct Root { int root; ~Root(); };\n"
        "struct Part : virtual Root { int part; Part(); ~Part(); };\n"
        "struct Job : Part { int a; };",
        "Root::~Root() {}\nPart::Part() {}\nPart::~Part() {}",
    ),
    _hidden(
        "unwound_base_destructor",
        "struct Root { int root; ~Root(); };\nstruct Part { int part; Part(); };\n"
        "struct Job : Root, Part { int a; ~Job(); };",
        "Root::~Root() {}\nPart::Part() {}\nJob::~Job() {}",
    ),
    _hidden(
        "grandparent_type_info",
        "struct Root { virtual int f(int v); };\n"
        "struct Part : Root { int part; Part(); virtual int f(int v) { return v; } };\n"
        "struct Job : Part { int a; };",
        "int Root::f(int v) { return v; }\nPart::Part() {}",
    ),
    _edit(
        "called_class_hidden",
        _PLUG,
        "int Plug::stop(int v) { return v; }",
        "Plug p; r = p.stop(3);",
        ("struct Plug", 'struct __attribute__((visibility("hidden"))) Plug'),
    ),
    _edit(
        "destructor_became_inline",
        "struct Job { int a; ~Job(); };",
        "Job::~Job() {}",
        "Job j; j.a = 1; r = j.a;",
        ("~Job();", "~Job() {}"),
        ("Job::~Job() {}", ""),
    ),
    _edit(
        "constructor_became_inline",
        "struct Job { int a; Job(); };",
        "Job::Job() : a(1) {}",
        "Job j; r = j.a;",
        ("Job();", "Job() : a(1) {}"),
        ("Job::Job() : a(1) {}", ""),
    ),
    _edit(
        "base_destructor_became_inline",
        "struct Root { ~Root(); };\nstruct Job : Root { int a; };",
        "Root::~Root() {}",
        "Job j; j.a = 1; r = j.a;",
        ("~Root();", "~Root() {}"),
        ("Root::~Root() {}", ""),
    ),
    _edit(
        "inherited_virtual_became_inline",
        "struct Root { virtual int f(int v); virtual int g(int v); };\n"
        "struct Job : Root { int a; };",
        "int Root::f(int v) { return v; }\nint Root::g(int v) { return v; }",
        "Job j; Job &k = j; r = k.f(2);",
        ("virtual int g(int v);", "virtual int g(int v) { return v; }"),
        ("\nint Root::g(int v) { return v; }", ""),
    ),
    _edit(
        "library_stopped_constructing_inline_class",
        "struct Job { virtual int run(int v) { return v; } };",
        "Job *make() { return new Job(); }",
        "Job j; Job &k = j; r = k.run(2);",
        ("Job *make() { return new Job(); }", ""),
    ),
    _edit(
        "override_answers_differently",
        "struct Fig { virtual ~Fig(); virtual int area(); };\n"
        "struct Circ : Fig { int radius; };\nFig *circ();",
        "Fig::~Fig() {}\nint Fig::area() { return 4; }\nFig *circ() { return new Circ(); }",
        "Circ q; r = q.area();",
        ("int radius;", "int area() override; int radius;"),
        add=("", "\nint Circ::area() { return 9; }"),
    ),
)

# --- which overload a call picks ---------------------------------------------


def _overload(
    name: str, old: str, new: str, client: str, client_decl: str = ""
) -> Witness:
    """``pick(old)`` answers 1; the new release adds ``pick(new)``, which
    answers 2."""
    return _edit(
        f"overload_{name}",
        f"int pick({old});",
        f"int pick({old}) {{ return 1; }}",
        client,
        client_decl=client_decl,
        add=(f"\nint pick({new});", f"\nint pick({new}) {{ return 2; }}"),
    )


_OVERLOADS = (
    _overload("value_beside_const_reference", "int", "const int &", "r = pick(1);"),
    _overload("char_prefers_promotion", "int", "double", "r = pick('a');"),
    _overload("bool_prefers_promotion", "int", "long", "r = pick(true);"),
    _overload("char_between_conversions", "long", "double", "r = pick('a');"),
    _overload(
        "lvalue_prefers_reference", "const int &", "int &", "int v = 1; r = pick(v);"
    ),
    _overload("rvalue_ignores_reference", "const int &", "int &", "r = pick(1);"),
    _overload(
        "rvalue_prefers_rvalue_reference", "const int &", "int &&", "r = pick(1);"
    ),
    _overload(
        "lvalue_value_beside_reference", "int", "int &", "int v = 1; r = pick(v);"
    ),
    _overload(
        "pointer_prefers_no_qualification",
        "const char *",
        "char *",
        "char c = 0; r = pick(&c);",
    ),
    _overload(
        "pointer_prefers_void_to_bool", "bool", "void *", "int v = 1; r = pick(&v);"
    ),
    _overload(
        "converted_value_beside_reference", "long", "const long &", "r = pick(1);"
    ),
    _overload(
        "converted_temporary_prefers_rvalue", "const long &", "long &&", "r = pick(1);"
    ),
    _overload(
        "lvalue_ignores_similar_rvalue_reference",
        "const char *",
        "const char *&&",
        "char c = 0; char *p = &c; r = pick(p);",
    ),
    _overload("rvalue_prefers_nonconst", "const int &&", "int &&", "r = pick(1);"),
)


def _on_temporary(name: str, new: str) -> Witness:
    """``pick(new) &&`` joins ``pick(int)``; the object is a temporary."""
    return _edit(
        f"member_{name}",
        "struct Job { int pick(int v); };",
        "int Job::pick(int) { return 1; }",
        "r = Job().pick(1);",
        ("int pick(int v);", f"int pick(int v); int pick({new}v) &&;"),
        add=("", f"\nint Job::pick({new}) && {{ return 2; }}"),
    )


_MEMBERS = (
    _on_temporary("rvalue_overload_converts", "long "),
    _on_temporary("rvalue_overload_ties", "const int &"),
)

# --- which result or argument converts ---------------------------------------


def _result(name: str, old: str, new: str, to: str) -> Witness:
    return _edit(
        f"result_{name}",
        f"{old}give();",
        f"{old}give() {{ return 0; }}",
        f"{to}p = give(); r = p == 0;",
        (f"{old}give()", f"{new}give()"),
    )


def _argument(name: str, old: str, new: str, given: str) -> Witness:
    """An ``extern "C"`` parameter: only the source sees its type."""
    return _edit(
        f"argument_{name}",
        f'extern "C" int take({old}p);',
        f"int take({old}p) {{ return p == 0; }}",
        f"{given}p = 0; r = take(p);",
        (f"take({old}p)", f"take({new}p)"),
    )


_CONVERSIONS = (
    _result("pointee_const_removed", "const char *", "char *", "const char *"),
    _result("pointee_const_added", "char *", "const char *", "char *"),
    _result("pointer_read_as_void", "char *", "void *", "const void *"),
    _result("const_pointer_read_as_void", "int *", "const int *", "void *"),
    _argument("became_void", "char *", "void *", "char *"),
    _argument("inner_const_added", "char **", "const char **", "char **"),
    _argument("every_const_added", "char **", "const char *const *", "char **"),
)

# --- which definition the dynamic linker binds -------------------------------


def _versions(name: str, old: str, new: str) -> Witness:
    text = "int vget(int v);\nint wget(int v);"
    body = "int vget(int v) { return v; }\nint wget(int v) { return v; }"
    text, body = (f'extern "C" {{\n{t}\n}}' for t in (text, body))
    # An import from libc, as every real library has: glibc asserts on a
    # versioned reference to a library without any version section.
    body = (
        f'#include <cstdlib>\n{body}\nint home() {{ return std::getenv("HOME") != 0; }}'
    )
    return Witness(name, (text,) * 2, (body,) * 2, "r = vget(3);", script=(old, new))


_ALL = "V1 { global: vget; wget; };"
_VERSIONS = (
    _versions("symbol_versions_introduced", "", _ALL),
    _versions("symbol_versions_dropped", _ALL, ""),
    _versions("symbol_moved_node", _ALL, "V1 { global: wget; }; V2 { global: vget; };"),
    _versions("symbol_left_its_node", _ALL, "V1 { global: wget; };"),
    _versions("node_replaced", _ALL, "V2 { global: vget; wget; };"),
)

# --- which template a call picks ---------------------------------------------


def _template(name: str, old: str, new: str, client: str = "r = g(3);") -> Witness:
    """``g`` as *old* answers ``v * 2``; the new release adds *new*."""
    return _edit(f"template_{name}", old, "", client, add=("\n" + new, ""))


_G = "template <class T> int g(T v) { return 2; }"
_TEMPLATES = (
    _template(
        "defaulted_overload_ties",
        _G,
        "template <class T> int g(T v, T w = 2) { return 9; }",
    ),
    _template(
        "const_reference_ties", _G, "template <class T> int g(const T &v) { return 9; }"
    ),
    _template(
        "reference_ignores_rvalue", _G, "template <class T> int g(T &v) { return 9; }"
    ),
    _template(
        "pack_is_less_specialized",
        _G,
        "template <class... T> int g(T... v) { return 9; }",
    ),
    _template(
        "fixed_beats_pack",
        "template <class... T> int g(T... v) { return 2; }",
        "template <class T, class... U> int g(T v, U... w) { return 9; }",
        "r = g(3, 4);",
    ),
    _template(
        "pointer_prefers_no_qualification",
        "template <class T> int g(const T *v) { return 2; }",
        "template <class T> int g(T *v) { return 9; }",
        "int v = 1; r = g(&v);",
    ),
    _template(
        "pointer_beats_value",
        _G,
        "template <class T> int g(T *v) { return 9; }",
        "int v = 1; r = g(&v);",
    ),
    _edit(
        "template_pointee_const_added",
        "template <class T> int g(T *v) { return 2; }",
        "",
        "int v = 1; r = g(&v);",
        ("g(T *v)", "g(const T *v)"),
    ),
    _edit(
        "template_every_const_added",
        "template <class T> int g(T **v) { return 2; }",
        "",
        "int v = 1; int *p = &v; r = g(&p);",
        ("g(T **v)", "g(const T *const *v)"),
    ),
    _template(
        "undeduced_parameter_is_ignored",
        _G,
        "template <class T, class U> int g(T v) { return 9; }",
    ),
    _template(
        "defaulted_parameter_ties",
        _G,
        "template <class T, class U = int> int g(T v) { return 9; }",
    ),
    _edit(
        "template_partial_specializations_tie",
        "template <class T, class U> struct K { static const int v = 1; };\n"
        "template <class T> struct K<T *, int> { static const int v = 2; };",
        "",
        "r = K<int *, int>::v + 0;",
        add=(
            "\ntemplate <class T> struct K<int *, T> { static const int v = 3; };",
            "",
        ),
    ),
)

# --- what the compiler writes for a class around a member of class type ---


def _box(
    name: str,
    part: str,
    definitions: str,
    client: str,
    *pairs: tuple[str, str],
    box: str = "",
) -> Witness:
    """``Box`` holds a ``Part``, whose members one of *pairs* edits."""
    return _edit(
        name,
        f"struct Part {{ int v; {part} }};\nstruct Box {{ int a; Part p; {box} }};\n"
        "int take(Box b);",
        f"{definitions}\nint take(Box b) {{ return b.a + b.p.v; }}",
        client,
        *pairs,
    )


_PARTS = (
    _box(
        "aggregate_part_constructor_became_inline",
        "Part();",
        "Part::Part() : v(2) {}",
        "Box b = {}; r = b.p.v;",
        ("Part();", "Part() : v(2) {}"),
        ("Part::Part() : v(2) {}", ""),
    ),
    _box(
        "aggregate_part_constructor_became_explicit",
        "Part();",
        "Part::Part() : v(2) {}",
        "Box b = {}; r = b.p.v;",
        ("Part();", "explicit Part();"),
    ),
    _box(
        "assigned_part_operator_became_inline",
        "Part &operator=(const Part &o);",
        "Part &Part::operator=(const Part &o) { v = o.v; return *this; }",
        "Box b, c; b.a = 1; b.p.v = 2; c = b; r = c.p.v;",
        (
            "operator=(const Part &o);",
            "operator=(const Part &o) { v = o.v; return *this; }",
        ),
        ("Part &Part::operator=(const Part &o) { v = o.v; return *this; }", ""),
    ),
    _box(
        "moved_part_deletes_its_move",
        "Part(); Part(const Part &o);",
        "Part::Part() : v(2) {}\nPart::Part(const Part &o) : v(o.v) {}",
        "Box b; Box c(static_cast<Box &&>(b)); r = c.p.v;",
        ("Part(const Part &o);", "Part(const Part &o); Part(Part &&) = delete;"),
    ),
    _box(
        "part_destructor_became_throwing",
        "~Part();",
        "Part::~Part() {}",
        "r = noexcept(Box());",
        ("~Part();", "~Part() noexcept(false);"),
        ("Part::~Part() {}", "Part::~Part() noexcept(false) {}"),
    ),
    _box(
        "copied_part_gained_move",
        "Part() = default; Part(const Part &) = default;",
        "",
        "Box b; b.a = 1; b.p.v = 2; r = take(b);",
        ("Part(const Part &)", "Part(Part &&o) : v(o.v) {} Part(const Part &)"),
        box="~Box() = default;",
    ),
    _edit(
        "innermost_part_gained_destructor",
        "struct Core { int v; };\nstruct Part { Core c; };\nstruct Box { Part p; };\n"
        "int take(Box b);",
        "int take(Box b) { return b.p.c.v; }",
        "Box b; b.p.c.v = 2; r = take(b);",
        ("struct Core { int v; }", "struct Core { int v; ~Core(); }"),
        add=("", "\nCore::~Core() {}"),
    ),
)

# --- newer constructs: conditions that hold, members nobody reads -----------


def _newer(name: str, old: str, new: str, client: str, **more: str) -> Witness:
    source = more.get("source", "")
    return Witness(
        name,
        (old, new),
        (source, source),
        client,
        more.get("client_decl", ""),
        std="c++20",
    )


_PROMISE = """#include <coroutine>
struct Task {
  struct promise_type {
    int value; %s
    Task get_return_object() {
      return Task{std::coroutine_handle<promise_type>::from_promise(*this)}; }
    std::suspend_always initial_suspend() noexcept { return {}; }
    std::suspend_always final_suspend() noexcept { return {}; }
    void return_value(int v) { value = v; }
    void unhandled_exception() {}
  };
  std::coroutine_handle<promise_type> handle;
};
int finish(Task task);"""
_LESS = "struct Less {};\n"
_KEY = "int key(const Node &n) { return n.key; }"

_NEWER = (
    _newer(
        "second_shared_empty_member",
        _LESS + "struct Node { [[no_unique_address]] Less a; int key; };\n"
        "int key(const Node &n);",
        _LESS + "struct Node { [[no_unique_address]] Less a; "
        "[[no_unique_address]] Less b; int key; };\nint key(const Node &n);",
        "Node n{}; n.key = 5; r = key(n);",
        source=_KEY,
    ),
    _newer(
        "trailing_empty_member_shares",
        _LESS + "struct Node { int key; Less a; };\nint key(const Node *n);",
        _LESS + "struct Node { int key; [[no_unique_address]] Less a; };\n"
        "int key(const Node *n);",
        "Node n[2]{}; n[1].key = 5; r = key(n);",
        source="int key(const Node *n) { return n[1].key; }",
    ),
    _newer(
        "promise_member_appended",
        _PROMISE % "",
        _PROMISE % "void *owner = nullptr;",
        "r = finish(work());",
        source="int finish(Task t) { t.handle.resume(); "
        "int v = t.handle.promise().value; t.handle.destroy(); return v; }",
        client_decl="Task work() { co_return 6; }",
    ),
    _newer(
        "consteval_with_constant_arguments",
        "constexpr int twice(int v) { return 2 * v; }",
        "consteval int twice(int v) { return 2 * v; }",
        "r = twice(3);",
    ),
    _newer(
        "consteval_address_taken",
        "constexpr int twice(int v) { return 2 * v; }",
        "consteval int twice(int v) { return 2 * v; }",
        "int (*f)(int) = twice; r = f(3);",
    ),
    _newer(
        "function_object_only_called",
        "inline int same(int v) { return v; }",
        "struct Same { int operator()(int v) const { return v; } };\n"
        "inline constexpr Same same{};",
        "r = same(3);",
    ),
    _newer(
        "member_constraint_that_holds",
        "template <class T> struct Lane { T v; int width() const { return 8; } };",
        "template <class T> struct Lane { T v; "
        "int width() const requires (sizeof(T) >= 4) { return 8; } };",
        "Lane<int> x{1}; r = x.width();",
    ),
    _newer(
        "failed_member_constraint_unused",
        "template <class T> struct Lane { T v; int width() const { return 8; } };",
        "template <class T> struct Lane { T v; "
        "int width() const requires (sizeof(T) >= 4) { return 8; } };",
        "Lane<char> x{1}; r = x.v;",
    ),
    _newer(
        "assertion_that_holds",
        "template <class T> struct Lane { T v; };",
        "template <class T> struct Lane { static_assert(sizeof(T) >= 4); T v; };",
        "Lane<int> x{1}; r = x.v;",
    ),
    _newer(
        "explicit_condition_still_false",
        "struct Span { template <class T> explicit(sizeof(T) > 8) Span(T v) "
        ": n((int)v) {} int n; };\ninline int len(Span s) { return s.n; }",
        "struct Span { template <class T> explicit(sizeof(T) > 4) Span(T v) "
        ": n((int)v) {} int n; };\ninline int len(Span s) { return s.n; }",
        "r = len(4);",
    ),
    _newer(
        "copy_enabled_beside_a_move",
        "struct Ticket { explicit Ticket(int v) : id(v) {} "
        "Ticket(const Ticket &) = delete; Ticket(Ticket &&) = default; int id; };\n"
        "Ticket issue(int v);",
        "struct Ticket { explicit Ticket(int v) : id(v) {} "
        "Ticket(const Ticket &) = default; Ticket(Ticket &&) = default; int id; };\n"
        "Ticket issue(int v);",
        "r = issue(4).id;",
        source="Ticket issue(int v) { return Ticket(v); }",
    ),
)

WITNESSES: tuple[Witness, ...] = (
    *_PADDING,
    *_TABLES,
    *_VIRTUAL_BASES,
    *_DEFINITIONS,
    *_PARTS,
    *_OVERLOADS,
    *_MEMBERS,
    *_CONVERSIONS,
    *_VERSIONS,
    *_TEMPLATES,
    *_NEWER,
)
