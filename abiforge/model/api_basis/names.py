"""The API basis: what a class says beside its functions, and the names a header offers.

``cxx_api_names`` holds the C++ constructs (friends, member initializers, class
attributes, nested names, using-declarations, inline namespaces, deprecation);
``c_api_names`` the function attributes both languages spell. The matching
proofs are ``AbiLean.ApiBasis.Names``.

A warning (deprecated, nodiscard, format) never rejects a client on its own.
A client that builds with ``-Werror`` is the exception, and the reason those
edits may be reported as a risk.
"""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Family, Fixture

_WERROR = "the attribute only warns; a client that builds with -Werror is the risk"

FIXTURES: dict[str, Fixture] = {
    # -- friends
    "vault": Fixture(
        "class",
        "class NaVault { public: NaVault(); int open() const; private: int code; };",
        "NaVault o; r += o.open();",
        "NaVault::NaVault() : code(3) {}\nint NaVault::open() const { return code; }",
    ),
    "peer": Fixture(
        "class",
        "class NaCache { public: NaCache(); int hits() const; "
        "private: friend class NaCacheTest; int count; };",
        "NaCache o; r += o.hits() + NaCacheTest::peek(o);",
        "NaCache::NaCache() : count(4) {}\nint NaCache::hits() const { return count; }",
        client_decl="class NaCacheTest { public: static int peek(const NaCache &c) "
        "{ return c.count; } };",
    ),
    "valve": Fixture(
        "class",
        "class NaPump { public: explicit NaPump(int v) : rate(v) {} "
        "int flow() const { return rate; } private: friend class NaValve; int rate; };\n"
        "class NaValve { public: int read(const NaPump &p) const; };",
        "NaPump p(5); NaValve o; r += o.read(p) + p.flow();",
        "int NaValve::read(const NaPump &p) const { return p.flow(); }",
    ),
    # -- default member initializers: the client's own code
    "opts": Fixture(
        "class",
        "struct NaOpts { int depth; int mode; };\nint na_run(const NaOpts &o);",
        "NaOpts o = {4}; r += na_run(o);",
        "int na_run(const NaOpts &o) { return o.depth * 10 + o.mode; }",
        since=201402,
    ),
    "limits": Fixture(
        "class",
        "struct NaLimits { int depth = 4; int width = 3; };\n"
        "int na_area(const NaLimits &o);",
        "NaLimits o{}; r += na_area(o);",
        "int na_area(const NaLimits &o) { return o.depth * 10 + o.width; }",
    ),
    # -- class attributes and class keys
    "status": Fixture(
        "class",
        "struct NaStatus { int code; bool ok() const { return code == 0; } };\n"
        "NaStatus na_open(int v);",
        "na_open(1); r += na_open(0).ok();",
        "NaStatus na_open(int v) { NaStatus s = {v}; return s; }",
    ),
    "token": Fixture(
        "class",
        "struct NaToken { int v; };\nint na_spend(const NaToken &t);",
        "NaToken t = {6}; r += na_spend(t);",
        "int na_spend(const NaToken &t) { return t.v; }",
    ),
    "pair": Fixture(
        "class",
        "struct NaPair { int a; int b; };\nint na_sum(const NaPair &p);",
        "NaPair p; p.a = 1; p.b = 2; r += na_sum(p);",
        "int na_sum(const NaPair &p) { return p.a + p.b; }",
    ),
    # -- data members: access and qualifiers
    "gauge": Fixture(
        "class",
        "class NaGauge { public: NaGauge(); int level; private: int raw; };",
        "NaGauge o; r += o.level;",
        "NaGauge::NaGauge() : level(2), raw(3) { (void)raw; }",
    ),
    "quota": Fixture(
        "class",
        "struct NaQuota { mutable int hits; int cap; };\nint na_quota(const NaQuota &q);",
        "const NaQuota q = {1, 2}; q.hits += 4; r += na_quota(q);",
        "int na_quota(const NaQuota &q) { return q.hits + q.cap; }",
    ),
    "cell": Fixture(
        "class",
        "struct NaCell { int value; };\nint na_cell(const NaCell &c);",
        "NaCell c = {1}; int *p = &c.value; *p = 5; r += na_cell(c);",
        "int na_cell(const NaCell &c) { return c.value; }",
    ),
    "plan": Fixture(
        "class",
        "struct NaPlan { const int cap; };\nint na_plan(const NaPlan &p);",
        "NaPlan p = {7}; r += na_plan(p) + p.cap;",
        "int na_plan(const NaPlan &p) { return p.cap; }",
    ),
    # -- nested names, layout rules, dispatch
    "map": Fixture(
        "class",
        "class NaMap { public: class Entry { public: int key; }; int size() const; };",
        "NaMap o; NaMap::Entry e = {3}; r += o.size() + e.key;",
        "int NaMap::size() const { return 8; }",
    ),
    "frame": Fixture(
        "class",
        "struct NaHead { int id; char kind; };\n"
        "struct NaFrame : NaHead { char flag; };\nint na_flag(const NaFrame &f);",
        "NaFrame f; f.id = 1; f.flag = 7; r += na_flag(f);",
        "int na_flag(const NaFrame &f) { return f.id * 10 + f.flag; }",
    ),
    "sink": Fixture(
        "class",
        "class NaSink { public: NaSink(); virtual ~NaSink(); virtual int write(int v); };",
        "NaSink o; r += o.write(3);",
        "NaSink::NaSink() {}\nNaSink::~NaSink() {}\n"
        "int NaSink::write(int v) { return v + 1; }",
    ),
    "tariff": Fixture(
        "class",
        "struct NaTariff { int rate(int v) const; };\n"
        "struct NaNight : NaTariff { int hour; };",
        "NaNight o; r += o.rate(3);",
        "int NaTariff::rate(int v) const { return v; }",
    ),
    # -- hidden friends
    "point": Fixture(
        "hidden_friend",
        "struct NaPoint { int x; friend int na_norm(const NaPoint &p) "
        "{ return p.x * 2; } };",
        "NaPoint p = {3}; r += na_norm(p);",
    ),
    "shape": Fixture(
        "hidden_friend",
        "struct NaShape { int w; friend int na_perim(const NaShape &s); };",
        "NaShape s = {2}; r += na_perim(s);",
        '__attribute__((visibility("default"))) '
        "int na_perim(const NaShape &s) { return s.w * 4; }",
    ),
    "money": Fixture(
        "hidden_friend",
        "struct NaMoney { int cents; };",
        "NaMoney m = {5}; r += na_describe(m);",
        client_decl="template <class T> int na_describe(const T &) { return 1; }",
    ),
    # -- using-declarations and namespace aliases
    "tok": Fixture(
        "using_declaration",
        "namespace na_core { struct Tok { int v; }; int read(const Tok &t); }\n"
        "namespace na_api { int version(); }",
        "na_core::Tok t = {5}; r += na_core::read(t) + na_api::version();",
        "int na_core::read(const na_core::Tok &t) { return t.v; }\n"
        "int na_api::version() { return 2; }",
    ),
    "knob": Fixture(
        "using_declaration",
        "struct NaDial { int set(int v); };\n"
        "struct NaKnob : NaDial { int set(double v); };",
        "NaKnob o; r += o.set(3);",
        "int NaDial::set(int v) { return v; }\n"
        "int NaKnob::set(double v) { return (int)v + 100; }",
    ),
    "reader": Fixture(
        "using_declaration",
        "namespace na_old { struct Reader { int pos; int next(); }; }",
        "na_old::Reader o = {4}; r += o.next();",
        "int na_old::Reader::next() { return ++pos; }",
    ),
    "span": Fixture(
        "using_declaration",
        "namespace na_was { struct Span { int lo; int hi; "
        "int len() const { return hi - lo; } }; }",
        "na_was::Span s = {2, 6}; r += s.len();",
    ),
    # -- inline namespaces
    "parse": Fixture(
        "inline_namespace",
        "namespace na_fmt { int parse(int v); }",
        "r += na_fmt::parse(3);",
        "int na_fmt::parse(int v) { return v + 1; }",
    ),
    "emit": Fixture(
        "inline_namespace",
        "namespace na_out { inline namespace v1 { int emit(int v); } }",
        "r += na_out::emit(3);",
        "int na_out::v1::emit(int v) { return v + 2; }",
    ),
    "load": Fixture(
        "inline_namespace",
        "namespace na_io { inline namespace v1 { int load(int v); } }",
        "r += na_io::load(3);",
        "int na_io::v1::load(int v) { return v + 3; }",
    ),
    # -- deprecation
    "legacy": Fixture(
        "deprecation",
        "int na_legacy(int v);",
        "r += na_legacy(1);",
        "int na_legacy(int v) { return v; }",
    ),
    "relic": Fixture(
        "deprecation",
        "class NaRelic { public: NaRelic(); int go(int v); static int total; };",
        "NaRelic o; r += o.go(2) + NaRelic::total;",
        "int NaRelic::total = 3;\nNaRelic::NaRelic() {}\n"
        "int NaRelic::go(int v) { return v; }",
    ),
    "revived": Fixture(
        "deprecation",
        "class [[deprecated]] NaRevived { public: [[deprecated]] int go(int v); };",
        "NaRevived o; r += o.go(2);",
        "int NaRevived::go(int v) { return v; }",
    ),
    # -- noreturn: exceptions let a client observe the call and go on
    "raise": Fixture(
        "attribute",
        "void na_raise(int code);",
        "try { na_raise(3); } catch (int e) { r += e; }",
        "void na_raise(int code) { throw code; }",
    ),
    "bail": Fixture(
        "attribute",
        "[[noreturn]] void na_bail(int code);",
        "try { na_bail(3); } catch (int e) { r += e; }",
        "void na_bail(int code) { throw code; }",
    ),
    "check": Fixture(
        "attribute",
        "class NaCheck { public: int verify(int v); static int probe(int v); };",
        "NaCheck o; o.verify(1); r += o.verify(2) + NaCheck::probe(3);",
        "int NaCheck::verify(int v) { return v; }\nint NaCheck::probe(int v) { return v; }",
    ),
}

C_FIXTURES: dict[str, Fixture] = {
    "commit": Fixture(
        "attribute",
        "int nc_commit(int v);",
        "nc_commit(1); r += nc_commit(2);",
        "int nc_commit(int v) { return v; }",
    ),
    "fetch": Fixture(
        "attribute",
        "__attribute__((warn_unused_result)) int nc_fetch(int v);",
        "r += nc_fetch(2);",
        "int nc_fetch(int v) { return v; }",
    ),
    "log": Fixture(
        "attribute",
        "int nc_log(const char *fmt, ...);",
        'r += nc_log("%d", 3);',
        "int nc_log(const char *fmt, ...) { return fmt[0] == '%'; }",
    ),
    "hash": Fixture(
        "attribute",
        "int nc_hash(const char *s);",
        'r += nc_hash("ab") + nc_hash("ab");',
        "int nc_hash(const char *s) { return s[0] * 3 + s[1]; }",
    ),
    "alloc": Fixture(
        "attribute",
        "void *nc_alloc(size_t n); void nc_free(void *p);",
        "int *p = (int *)nc_alloc(sizeof(int)); *p = 4; r += *p; nc_free(p);",
        "static int nc_pool[16];\n"
        "void *nc_alloc(size_t n) { return n <= sizeof nc_pool ? nc_pool : 0; }\n"
        "void nc_free(void *p) { (void)p; }",
    ),
}


def _edit(
    name: str,
    cls: str,
    fixture: str,
    outcomes: str,
    why: str,
    header: str | tuple[str, str],
    source: str | tuple[str, str] | None = None,
    kinds: str = "",
    **more: object,
) -> ApiEdit:
    """An edit whose texts are given whole, or as one ``(old, new)`` replacement."""
    base = (FIXTURES | C_FIXTURES)[fixture]
    old_client, rebuilt = outcomes.split("/")
    return ApiEdit(
        name,
        (cls,),
        fixture,
        old_client,
        rebuilt,
        why,
        header=_text(base.header, header),
        source=None if source is None else _text(base.source, source),
        kinds=tuple(kinds.split()),
        **more,  # type: ignore[arg-type]
    )


def _text(base: str, new: str | tuple[str, str]) -> str:
    if isinstance(new, str):
        return new
    if base.count(new[0]) != 1:
        raise ValueError(f"{new[0]!r} is not in the text exactly once")
    return base.replace(*new)


_RISK = "COMPATIBLE_WITH_RISK"

_CLASS_EDITS = (
    _edit(
        "friend_class_granted",
        "class/friend_class_added",
        "vault",
        "keeps/accepts",
        "A friend declaration grants access and declares nothing a client calls",
        ("private: int code", "private: friend class NaAuditor; int code"),
    ),
    _edit(
        "friend_class_withdrawn",
        "class/friend_class_removed",
        "peer",
        "keeps/rejects",
        "The header names NaCacheTest and defines it nowhere: the client's own "
        "class of that name loses access to NaCache::count",
        ("friend class NaCacheTest; ", ""),
    ),
    _edit(
        "library_friend_withdrawn",
        "class/friend_class_removed",
        "valve",
        "keeps/accepts",
        "The header defines NaValve, so only the library's own members used the "
        "access; a client cannot define another class of that name",
        ("friend class NaValve; ", ""),
    ),
    _edit(
        "member_initializer_gained",
        "class/member_initializer_added",
        "opts",
        "keeps/differs",
        "The client's code fills an element its braces omit: zero before, the "
        "initializer after a rebuild ([dcl.init.aggr])",
        ("int mode;", "int mode = 2;"),
        kinds="FIELD_DEFAULT_INITIALIZER_CHANGED",
    ),
    _edit(
        "member_initializer_revalued",
        "class/member_initializer_changed",
        "limits",
        "keeps/differs",
        "The initializer is compiled into the client's own code",
        ("int width = 3;", "int width = 5;"),
        kinds="FIELD_DEFAULT_INITIALIZER_CHANGED",
    ),
    _edit(
        "member_initializer_lost",
        "class/member_initializer_removed",
        "limits",
        "keeps/differs",
        "NaLimits{} zeroes the element after a rebuild; a plain NaLimits o; "
        "leaves it indeterminate",
        ("int width = 3;", "int width;"),
        kinds="FIELD_DEFAULT_INITIALIZER_REMOVED",
    ),
    _edit(
        "class_became_nodiscard",
        "class/attribute_change",
        "status",
        "keeps/accepts",
        f"nodiscard on a class is in no symbol: {_WERROR}",
        ("struct NaStatus", "struct [[nodiscard]] NaStatus"),
        kinds="FUNC_CONTRACT_ATTRIBUTE_ADDED",
        verdict_max=_RISK,
        since=201703,
    ),
    _edit(
        "class_gained_abi_tag",
        "class/attribute_change",
        "token",
        "breaks/accepts",
        "An ABI tag joins the class's mangled name (Itanium 5.1.4), so every "
        "function that takes the class has a new symbol",
        ("struct NaToken", 'struct __attribute__((abi_tag("v2"))) NaToken'),
        kinds="ABI_TAG_CHANGED",
    ),
    _edit(
        "class_key_respelled",
        "class/class_key_change",
        "pair",
        "keeps/accepts",
        "struct and class differ in default access only, stated here either way; "
        "the Itanium name does not hold the key",
        ("struct NaPair { int a;", "class NaPair { public: int a;"),
    ),
    _edit(
        "field_access_opened",
        "class/field_access_widened",
        "gauge",
        "keeps/accepts",
        "A private data member becomes nameable at the same offset",
        ("private: int raw", "public: int raw"),
        kinds="FIELD_ACCESS_WIDENED",
    ),
    _edit(
        "field_mutable_dropped",
        "class/field_mutable_change",
        "quota",
        "keeps/rejects",
        "Only a mutable member of a const object is writable ([dcl.stc])",
        ("mutable int hits", "int hits"),
        kinds="FIELD_LOST_MUTABLE",
    ),
    _edit(
        "field_const_gained",
        "class/field_cv_change",
        "cell",
        "keeps/rejects",
        "const int * does not convert to int *, and the member is not assignable",
        ("int value", "const int value"),
        kinds="FIELD_BECAME_CONST",
    ),
    _edit(
        "field_volatile_gained",
        "class/field_cv_change",
        "cell",
        "keeps/rejects",
        "volatile int * does not convert to int *",
        ("int value", "volatile int value"),
        kinds="FIELD_BECAME_VOLATILE",
    ),
    _edit(
        "field_const_dropped",
        "class/field_cv_change",
        "plan",
        "keeps/accepts",
        "Reading a member needs no const; offset and symbol are unchanged",
        ("const int cap", "int cap"),
        kinds="FIELD_LOST_CONST",
    ),
    _edit(
        "nested_type_gained",
        "class/nested_type_added",
        "map",
        "keeps/accepts",
        "A new member name of the class; no client used it",
        ("int size()", "class Cursor { public: int at; }; int size()"),
        kinds="TYPE_ADDED",
    ),
    _edit(
        "nested_type_dropped",
        "class/nested_type_removed",
        "map",
        "keeps/rejects",
        "NaMap::Entry names nothing; no function of the library mentions it",
        ("class Entry { public: int key; }; ", ""),
        kinds="TYPE_REMOVED",
    ),
    _edit(
        "field_hidden_lost_standard_layout",
        "class/standard_layout_lost",
        "frame",
        "breaks/accepts",
        "A private member makes NaHead no POD for layout (Itanium 1.1), so "
        "NaFrame puts flag into its tail padding: offset 5, not 8",
        ("char kind;", "private: char kind;"),
        kinds="STANDARD_LAYOUT_LOST TYPE_FIELD_OFFSET_CHANGED",
        needs=("natural_layout",),
    ),
    _edit(
        "class_gained_pure_virtual",
        "class/became_abstract",
        "sink",
        "breaks/rejects",
        "No object of an abstract class exists ([class.abstract]), and the "
        "definition an old client calls is gone",
        ("write(int v);", "write(int v) = 0;"),
        ("\nint NaSink::write(int v) { return v + 1; }", ""),
        kinds="TYPE_BECAME_ABSTRACT",
    ),
    _edit(
        "base_member_redeclared",
        "class/base_member_hidden",
        "tariff",
        "keeps/differs",
        "Lookup stops at NaNight::rate; an old binary still calls NaTariff::rate",
        ("int hour;", "int hour; int rate(int v) const;"),
        (
            "{ return v; }",
            "{ return v; }\nint NaNight::rate(int v) const { return v / 2; }",
        ),
        kinds="BASE_MEMBER_HIDDEN",
    ),
)

_FRIEND_EDITS = (
    _edit(
        "friend_function_captures_call",
        "hidden_friend/friend_function_added",
        "money",
        "keeps/differs",
        "Argument-dependent lookup finds the friend, and a non-template beats "
        "the client's own template",
        "struct NaMoney { int cents; friend int na_describe(const NaMoney &m) "
        "{ return m.cents; } };",
        kinds="HIDDEN_FRIEND_ADDED",
    ),
    _edit(
        "exported_friend_dropped",
        "hidden_friend/friend_function_removed",
        "shape",
        "breaks/rejects",
        "The friend was defined in the library: its symbol and its name are gone",
        ("friend int na_perim(const NaShape &s); ", ""),
        "",
        kinds="FUNC_REMOVED HIDDEN_FRIEND_REMOVED",
    ),
    _edit(
        "friend_moved_to_namespace_scope",
        "hidden_friend/friend_became_namespace_scope",
        "point",
        "keeps/accepts",
        "The name stays reachable by argument-dependent lookup and becomes "
        "visible to ordinary lookup; both definitions are inline",
        "struct NaPoint { int x; };\n"
        "inline int na_norm(const NaPoint &p) { return p.x * 2; }",
    ),
    _edit(
        "exported_friend_declared_at_namespace_scope",
        "hidden_friend/friend_became_namespace_scope",
        "shape",
        "keeps/accepts",
        "A namespace-scope declaration of the same function: same symbol, wider lookup",
        ("s); };", "s); };\nint na_perim(const NaShape &s);"),
    ),
)

_USING_EDITS = (
    _edit(
        "namespace_using_gained",
        "using_declaration/using_added",
        "tok",
        "keeps/accepts",
        "na_api::Tok becomes a second name of one type; no symbol is made",
        ("na_api { ", "na_api { using na_core::Tok; "),
    ),
    _edit(
        "class_using_unhides_base_overload",
        "using_declaration/using_added",
        "knob",
        "keeps/differs",
        "set(int) joins the overloads of NaKnob: set(3) selects it over set(double)",
        ("NaDial { int set(double", "NaDial { using NaDial::set; int set(double"),
        kinds="OVERLOAD_ADDED",
    ),
    _edit(
        "namespace_alias_gained",
        "using_declaration/namespace_alias_added",
        "tok",
        "keeps/accepts",
        "A namespace alias is a new name and has no symbol",
        ("int version(); }", "int version(); }\nnamespace na_c = na_core;"),
    ),
    _edit(
        "class_moved_with_using",
        "using_declaration/entity_moved_with_using",
        "reader",
        "breaks/accepts",
        "The Itanium name holds the namespace the class is declared in, not the "
        "one that re-exports it",
        "namespace na_new { struct Reader { int pos; int next(); }; }\n"
        "namespace na_old { using na_new::Reader; }",
        "int na_new::Reader::next() { return ++pos; }",
        kinds="FUNC_REMOVED",
    ),
    _edit(
        "header_only_class_moved_with_using",
        "using_declaration/entity_moved_with_using",
        "span",
        "keeps/accepts",
        "No library symbol holds the class, and the old name still finds it",
        "namespace na_now { struct Span { int lo; int hi; "
        "int len() const { return hi - lo; } }; }\n"
        "namespace na_was { using na_now::Span; }",
    ),
)

_NAMESPACE_EDITS = (
    _edit(
        "function_entered_inline_namespace",
        "inline_namespace/inline_namespace_added",
        "parse",
        "breaks/accepts",
        "The Itanium name holds an inline namespace like any other; lookup sees "
        "through it",
        "namespace na_fmt { inline namespace v1 { int parse(int v); } }",
        ("na_fmt::parse", "na_fmt::v1::parse"),
        kinds="INLINE_NAMESPACE_MOVED",
    ),
    _edit(
        "function_left_inline_namespace",
        "inline_namespace/inline_namespace_removed",
        "emit",
        "breaks/accepts",
        "v1 leaves the symbol; na_out::emit still names the function",
        "namespace na_out { int emit(int v); }",
        ("na_out::v1::emit", "na_out::emit"),
        kinds="INLINE_NAMESPACE_MOVED",
    ),
    _edit(
        "versioned_namespace_not_inline",
        "inline_namespace/namespace_lost_inline",
        "load",
        "keeps/rejects",
        "An inline namespace is a using-directive in its parent "
        "([namespace.def]); without it na_io::load finds nothing, while the "
        "symbol keeps its v1",
        ("inline namespace v1", "namespace v1"),
        kinds="USING_DECLARATION_REMOVED",
    ),
    _edit(
        "inline_version_added_beside_old",
        "inline_namespace/old_version_kept",
        "load",
        "keeps/accepts",
        "The v1 symbol is still exported; a rebuilt call finds v2",
        "namespace na_io { namespace v1 { int load(int v); }\n"
        "inline namespace v2 { int load(int v); } }",
        ("v + 3; }", "v + 3; }\nint na_io::v2::load(int v) { return 3 + v; }"),
        kinds="FUNC_ADDED",
    ),
)

_DEPRECATION_EDITS = (
    _edit(
        "function_deprecated",
        "deprecation/deprecated_added",
        "legacy",
        "keeps/accepts",
        f"deprecated is in no symbol: {_WERROR}",
        "[[deprecated]] int na_legacy(int v);",
        kinds="FUNC_DEPRECATED_ADDED",
    ),
    _edit(
        "class_members_deprecated",
        "deprecation/deprecated_added",
        "relic",
        "keeps/accepts",
        f"deprecated is in no symbol of a constructor, method or static member: {_WERROR}",
        "class NaRelic { public: [[deprecated]] NaRelic(); "
        "[[deprecated]] int go(int v); [[deprecated]] static int total; };",
        kinds="FUNC_DEPRECATED_ADDED VAR_DEPRECATED_ADDED",
    ),
    _edit(
        "class_undeprecated",
        "deprecation/deprecated_removed",
        "revived",
        "keeps/accepts",
        "One warning fewer",
        "class NaRevived { public: int go(int v); };",
        kinds="FUNC_DEPRECATED_REMOVED TYPE_DEPRECATED_REMOVED",
    ),
)

_ATTRIBUTE_EDITS = (
    _edit(
        "noreturn_promised",
        "attribute/noreturn_added",
        "raise",
        "keeps/accepts",
        "na_raise never returned, so dropping the code after the call changes "
        "nothing; a client whose argument makes a function return is the risk",
        "[[noreturn]] void na_raise(int code);",
        kinds="FUNC_CONTRACT_ATTRIBUTE_ADDED",
        verdict_max=_RISK,
    ),
    _edit(
        "noreturn_withdrawn",
        "attribute/noreturn_removed",
        "bail",
        "keeps/accepts",
        "The function still never returns here. An old client holds no code "
        "after the call, so one whose argument makes a later body return runs "
        "off its end: that client is the risk",
        "void na_bail(int code);",
        kinds="FUNC_CONTRACT_ATTRIBUTE_REMOVED",
        verdict_max=_RISK,
    ),
    _edit(
        "methods_became_nodiscard",
        "attribute/nodiscard_added",
        "check",
        "keeps/accepts",
        f"nodiscard is in no symbol: {_WERROR}",
        "class NaCheck { public: [[nodiscard]] int verify(int v); "
        "[[nodiscard]] static int probe(int v); };",
        kinds="FUNC_CONTRACT_ATTRIBUTE_ADDED",
        verdict_max=_RISK,
        since=201703,
    ),
)

_C_EDITS = (
    _edit(
        "result_must_be_used",
        "attribute/nodiscard_added",
        "commit",
        "keeps/accepts",
        f"warn_unused_result is in no symbol: {_WERROR}",
        "__attribute__((warn_unused_result)) int nc_commit(int v);",
        kinds="FUNC_CONTRACT_ATTRIBUTE_ADDED",
        verdict_max=_RISK,
    ),
    _edit(
        "result_may_be_dropped",
        "attribute/nodiscard_removed",
        "fetch",
        "keeps/accepts",
        "The same calls compile to the same code with one warning fewer, "
        "-Werror or not",
        "int nc_fetch(int v);",
        kinds="FUNC_CONTRACT_ATTRIBUTE_REMOVED",
    ),
    _edit(
        "format_check_gained",
        "attribute/format_added",
        "log",
        "keeps/accepts",
        f"The compiler checks the arguments against the format: {_WERROR}",
        "__attribute__((format(printf, 1, 2))) int nc_log(const char *fmt, ...);",
        kinds="FUNC_CONTRACT_ATTRIBUTE_ADDED",
        verdict_max=_RISK,
    ),
    _edit(
        "function_declared_pure",
        "attribute/value_attribute_added",
        "hash",
        "keeps/accepts",
        "A rebuilt client may merge the two equal calls: the same result, since "
        "nc_hash reads only its argument; a client of a function that counts or "
        "writes is the risk",
        "__attribute__((pure)) int nc_hash(const char *s);",
        kinds="FUNC_CONTRACT_ATTRIBUTE_ADDED",
        verdict_max=_RISK,
    ),
    _edit(
        "allocator_declared_malloc",
        "attribute/allocation_attribute_change",
        "alloc",
        "keeps/accepts",
        "malloc and alloc_size let the client's compiler assume a fresh block "
        "of n bytes; a client that receives one block twice is the risk",
        "__attribute__((malloc, alloc_size(1))) void *nc_alloc(size_t n); "
        "void nc_free(void *p);",
        kinds="FUNC_CONTRACT_ATTRIBUTE_ADDED",
        verdict_max=_RISK,
    ),
)

EDITS: tuple[ApiEdit, ...] = (
    *_CLASS_EDITS,
    *_FRIEND_EDITS,
    *_USING_EDITS,
    *_NAMESPACE_EDITS,
    *_DEPRECATION_EDITS,
    *_ATTRIBUTE_EDITS,
)

FAMILIES: tuple[Family, ...] = (
    Family("cxx_api_names", "na", "c++", FIXTURES, EDITS),
    Family("c_api_names", "nc", "c", C_FIXTURES, _C_EDITS),
)
