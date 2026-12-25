"""Templates and concepts: one fixture per template, one edit per rule.

A client carries its own copy of what it instantiates, unless the header
declares the instantiation ``extern``: then it imports the library's. The
matching proofs are ``AbiLean.ApiBasis.Templates``."""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Family, Fixture

_CXX17 = 201703
_CXX20 = 202002


def _tmpl(header: str, client: str, source: str = "", since: int = 201103) -> Fixture:
    return Fixture("template", header, client, source, since=since)


def _concept(header: str, client: str, client_decl: str = "") -> Fixture:
    return Fixture("concept", header, client, "", client_decl, since=_CXX20)


FIXTURES: dict[str, Fixture] = {
    # Header-only function templates: the client owns every instantiation.
    "scale": _tmpl(
        "template <class T> T tl_scale(T v) { return v * 2; }",
        "r += tl_scale(3);",
    ),
    "describe": _tmpl(
        "template <class T> int tl_describe(T v) { return (int)sizeof(v); }",
        "int v = 3; r += tl_describe(&v);",
    ),
    "total": _tmpl(
        "template <class T> int tl_total(T v) { return (int)v; }",
        "r += tl_total(3);",
    ),
    "round": _tmpl(
        "template <class T> int tl_round(T v) { return (int)(v + T(1)); }",
        "r += tl_round(2.5);",
    ),
    # Class templates the client instantiates and nothing exports.
    "sink": _tmpl(
        "class TlSink { public: TlSink() : seed(1) {} "
        "template <class T> int put(T v) { return (int)v + seed; } "
        "template <class T> int peek(T v) const { return (int)v - seed; } "
        "int seed; };",
        "TlSink s; r += s.put(4) + s.peek(9);",
    ),
    "stack": _tmpl(
        "template <class T> struct TlStack { T top; "
        "T peek() const { return top; } bool empty() const { return !top; } };",
        "TlStack<int> s = {5}; r += s.peek() + s.empty();",
    ),
    "kind": _tmpl(
        "template <class T> struct TlKind { enum { value = 1 }; };",
        "r += TlKind<int *>::value;",
    ),
    "rank": _tmpl(
        "template <class T> struct TlRank { enum { value = 0 }; };\n"
        "template <class T> struct TlRank<T[]> { enum { value = 1 }; };",
        "r += TlRank<int[]>::value;",
    ),
    "limits": _tmpl(
        "template <class T> struct TlLimits { enum { digits = 0 }; };",
        "r += TlLimits<char>::digits;",
    ),
    "ring": _tmpl(
        "template <class T, int N = 4> struct TlRing { T slots[N]; };",
        "r += (int)sizeof(TlRing<int>);",
    ),
    "chunk": _tmpl(
        "template <class T, class Tag> struct TlChunk { T value; };",
        "TlChunk<int, char> c = {6}; r += c.value;",
    ),
    "grid": _tmpl(
        "template <int N> struct TlGrid { int cells[N]; };",
        "r += (int)(sizeof(TlGrid<3>) / sizeof(int));",
    ),
    "width": _tmpl(
        "template <class T> constexpr int tl_width = (int)sizeof(T);",
        "r += tl_width<int>;",
        since=_CXX17,
    ),
    "wrap": _tmpl(
        "template <class T> struct TlWrap { T value; };\nTlWrap(int) -> TlWrap<int>;",
        "TlWrap w{3}; r += (int)sizeof(w.value);",
        since=_CXX17,
    ),
    # Alias templates: another spelling of the type they name.
    "cell": _tmpl(
        "template <class T> using TlCell = T *;",
        "int v = 1; TlCell<int> c = &v; *c = 6; r += v;",
    ),
    "handle": _tmpl(
        "template <class T> using TlHandle = T *;\nint tl_deref(TlHandle<int> h);",
        "int v = 5; TlHandle<int> h = &v; r += tl_deref(h);",
        "int tl_deref(int *h) { return *h; }",
    ),
    # Class templates in the signature of an exported function.
    "gauge": _tmpl(
        "template <class T> struct TlGauge { T level; };\n"
        "int tl_level(const TlGauge<int> *g);",
        "TlGauge<int> g = TlGauge<int>(); g.level = 4; r += tl_level(&g);",
        "int tl_level(const TlGauge<int> *g) { return g->level; }",
    ),
    "event": _tmpl(
        "template <class Tag> struct TlEvent { int id; };\n"
        "int tl_event_id(const TlEvent<char> *e);",
        "TlEvent<char> e = {7}; r += tl_event_id(&e);",
        "int tl_event_id(const TlEvent<char> *e) { return e->id; }",
    ),
    "store": _tmpl(
        "template <class T> struct TlStore { T item; };\n"
        "int tl_store_read(const TlStore<int *> *s);",
        "int v = 8; TlStore<int *> s = TlStore<int *>(); s.item = &v; "
        "r += tl_store_read(&s);",
        "int tl_store_read(const TlStore<int *> *s) { return *s->item; }",
    ),
    "pen": _tmpl(
        "struct TlRed { int hue; };\n"
        "template <class Tag> struct TlPen { int ink; };\n"
        "int tl_ink(const TlPen<TlRed> *p);",
        "TlPen<TlRed> p = {6}; r += tl_ink(&p);",
        "int tl_ink(const TlPen<TlRed> *p) { return p->ink; }",
    ),
    "hash": _tmpl(
        "template <class T> int tl_hash(T v) { return (int)v; }\n"
        "template <> int tl_hash<int>(int v);",
        "r += tl_hash(3);",
        "template <> int tl_hash<int>(int v) { return v * 31; }",
    ),
    # Explicit instantiations.
    "pool": _tmpl(
        "template <class T> struct TlPool { T held; "
        "T take(T v) { return held + v; } };",
        "TlPool<int> p = {3}; r += p.take(1);",
    ),
    "bank": _tmpl(
        "template <class T> struct TlBank { T held; "
        "T take(T v) { return held + v; } };\n"
        "extern template struct TlBank<int>;",
        "TlBank<int> b = {3}; r += b.take(2);",
        "template struct TlBank<int>;",
    ),
    # Concepts.
    "sized": _concept(
        "template <class T> concept TlSized = sizeof(T) >= 2;",
        "r += TlSized<short>;",
    ),
    "small": _concept(
        "template <class T> concept TlSmall = sizeof(T) <= 8;\n"
        "template <TlSmall T> int tl_pack(T v) { return (int)v; }",
        "r += tl_pack(3LL);",
    ),
    "wide": _concept(
        "template <class T> requires (sizeof(T) >= 4)\n"
        "int tl_pad(T v) { return (int)v; }",
        "r += tl_pad(3);",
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
    verdict_max: str | None = None,
) -> ApiEdit:
    return ApiEdit(
        name,
        (cls if "/" in cls else f"template/{cls}",),
        fixture,
        old,
        rebuilt,
        why,
        header=header,
        source=source,
        kinds=tuple(kinds.split()),
        any_of=tuple(tuple(group.split()) for group in any_of),
        verdict_max=verdict_max,
    )


def _old(fixture: str) -> str:
    return FIXTURES[fixture].header


def _source(fixture: str) -> str:
    return FIXTURES[fixture].source


_OWN_COPY = "The client carries its own instantiation"
_ADDED = "A new name; no old call or symbol moves"
_MANGLED = "A specialization's name holds its template arguments (Itanium 5.1.5)"
#: A changed template parameter list, seen through an exported signature.
_REMANGLED = ("TEMPLATE_PARAM_TYPE_CHANGED FUNC_PARAMS_CHANGED FUNC_REMOVED",)
#: An instantiation the library no longer exports.
_UNEXPORTED = (
    "INSTANTIATION_MISSING_FROM_BINARY FUNC_REMOVED FUNC_VISIBILITY_CHANGED",
)
_ONE_MORE = ("FUNC_ADDED OVERLOAD_ADDED",)

EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "tmpl_function_template_added",
        "template_added",
        "scale",
        "keeps",
        "accepts",
        _ADDED,
        _old("scale") + "\ntemplate <class T> T tl_halve(T v) { return v / 2; }",
        kinds="FUNC_ADDED",
    ),
    _edit(
        "tmpl_class_template_added",
        "template_added",
        "stack",
        "keeps",
        "accepts",
        _ADDED,
        _old("stack") + "\ntemplate <class T> struct TlQueue { T front; };",
        kinds="TYPE_ADDED",
    ),
    _edit(
        "tmpl_function_template_removed",
        "template_removed",
        "scale",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; a rebuilt one finds no such name",
        "",
        kinds="INLINE_FUNCTION_REMOVED",
    ),
    _edit(
        "tmpl_class_template_removed",
        "template_removed",
        "stack",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; a rebuilt one finds no such name",
        "",
        kinds="TYPE_REMOVED",
    ),
    _edit(
        "tmpl_overload_of_other_arity",
        "function_template_overloaded",
        "scale",
        "keeps",
        "accepts",
        "A template of another arity is not viable for any old call; a client "
        "that writes auto f = &tl_scale<int> now names two functions",
        _old("scale") + "\ntemplate <class T> T tl_scale(T v, T by) { return v * by; }",
        any_of=_ONE_MORE,
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "tmpl_overload_more_specialized",
        "function_template_overloaded",
        "describe",
        "keeps",
        "differs",
        "Partial ordering prefers T * over T for the client's pointer",
        _old("describe") + "\ntemplate <class T> int tl_describe(T *) { return 1; }",
        any_of=_ONE_MORE,
    ),
    _edit(
        "tmpl_function_param_added",
        "function_template_signature_changed",
        "scale",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; the old call lacks an argument",
        "template <class T> T tl_scale(T v, T by) { return v * by; }",
        kinds="HEADER_ONLY_FUNCTION_PARAMS_CHANGED",
    ),
    _edit(
        "tmpl_function_param_defaulted",
        "function_template_signature_changed",
        "scale",
        "keeps",
        "accepts",
        f"{_OWN_COPY}, and the old call takes the default; a client that "
        "initializes int (*f)(int) with tl_scale<int> no longer compiles",
        "template <class T> T tl_scale(T v, T by = T(2)) { return v * by; }",
        kinds="HEADER_ONLY_FUNCTION_PARAMS_CHANGED",
        verdict_max="API_BREAK",
    ),
    _edit(
        "tmpl_function_param_by_reference",
        "function_template_signature_changed",
        "scale",
        "keeps",
        "accepts",
        f"{_OWN_COPY}, and const T & binds the old argument; a client that "
        "initializes int (*f)(int) with tl_scale<int> no longer compiles",
        "template <class T> T tl_scale(const T &v) { return v * 2; }",
        kinds="HEADER_ONLY_FUNCTION_PARAMS_CHANGED",
        verdict_max="API_BREAK",
    ),
    _edit(
        "tmpl_function_body_changed",
        "definition_changed",
        "scale",
        "keeps",
        "differs",
        f"{_OWN_COPY} of the old body; a rebuilt one computes the new value",
        "template <class T> T tl_scale(T v) { return v * 3; }",
        any_of=("INLINE_BODY_CHANGED TEMPLATE_BODY_CHANGED",),
    ),
    _edit(
        "tmpl_function_became_pack",
        "parameter_pack_change",
        "total",
        "keeps",
        "accepts",
        f"{_OWN_COPY}, and a pack deduced from one argument is that argument; "
        "a client that tests whether tl_total(1, 2) compiles gets another answer",
        "template <class... T> int tl_total(T... v) "
        "{ int all[] = {(int)v...}; int s = 0; for (int x : all) s += x; return s; }",
        kinds="HEADER_ONLY_FUNCTION_PARAMS_CHANGED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "tmpl_class_became_pack",
        "parameter_pack_change",
        "event",
        "breaks",
        "accepts",
        f"{_MANGLED}: a pack's are bracketed by J and E",
        "template <class... Tag> struct TlEvent { int id; };\n"
        "int tl_event_id(const TlEvent<char> *e);",
        any_of=_REMANGLED,
    ),
    _edit(
        "tmpl_class_param_added_defaulted",
        "param_added_defaulted",
        "event",
        "breaks",
        "accepts",
        f"{_MANGLED}, a defaulted one included",
        "template <class Tag, class Clock = int> struct TlEvent { int id; };\n"
        "int tl_event_id(const TlEvent<char> *e);",
        any_of=_REMANGLED,
    ),
    _edit(
        "tmpl_class_param_added_mandatory",
        "param_added_mandatory",
        "stack",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; TlStack<int> lacks an argument",
        "template <class T, class Alloc> struct TlStack { T top; "
        "T peek() const { return top; } bool empty() const { return !top; } };",
        kinds="MANDATORY_TEMPLATE_PARAM_ADDED",
    ),
    _edit(
        "tmpl_class_param_removed",
        "param_removed",
        "chunk",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; TlChunk<int, char> has an argument too many",
        "template <class T> struct TlChunk { T value; };",
        kinds="TEMPLATE_PARAMETER_LIST_CHANGED",
    ),
    _edit(
        "tmpl_class_param_retyped",
        "param_retyped",
        "grid",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; 3 is no type argument",
        "template <class T> struct TlGrid { int cells[(int)sizeof(T)]; };",
        kinds="TEMPLATE_PARAMETER_LIST_CHANGED",
    ),
    _edit(
        "tmpl_class_default_changed",
        "default_argument_change",
        "ring",
        "keeps",
        "differs",
        "The use supplies the default: only a rebuilt client names TlRing<int, 8>",
        "template <class T, int N = 8> struct TlRing { T slots[N]; };",
        kinds="TEMPLATE_PARAM_DEFAULT_CHANGED",
    ),
    _edit(
        "tmpl_partial_specialization_added",
        "partial_specialization_added",
        "kind",
        "keeps",
        "differs",
        "The more specialized pattern is chosen for the client's int *",
        _old("kind")
        + "\ntemplate <class T> struct TlKind<T *> { enum { value = 2 }; };",
        kinds="CLASS_TEMPLATE_SPECIALIZATION_CHANGED",
    ),
    _edit(
        "tmpl_partial_specialization_relayouts",
        "partial_specialization_added",
        "store",
        "breaks",
        "accepts",
        "TlStore<int *> keeps its name and gets the new pattern's layout",
        "template <class T> struct TlStore { T item; };\n"
        "template <class T> struct TlStore<T *> { long owner; T *item; };\n"
        "int tl_store_read(const TlStore<int *> *s);",
        kinds="TYPE_SIZE_CHANGED",
    ),
    _edit(
        "tmpl_partial_specialization_removed",
        "partial_specialization_removed",
        "rank",
        "keeps",
        "differs",
        "The primary template is chosen for the client's int[]",
        "template <class T> struct TlRank { enum { value = 0 }; };",
        kinds="CLASS_TEMPLATE_SPECIALIZATION_CHANGED",
    ),
    _edit(
        "tmpl_class_specialization_added",
        "specialization_added",
        "limits",
        "keeps",
        "differs",
        "The explicit specialization is chosen for the client's char",
        _old("limits")
        + "\ntemplate <> struct TlLimits<char> { enum { digits = 7 }; };",
        kinds="CLASS_TEMPLATE_SPECIALIZATION_CHANGED",
    ),
    _edit(
        "tmpl_function_specialization_added",
        "specialization_added",
        "round",
        "keeps",
        "differs",
        "The rebuilt client calls the library's tl_round<double>",
        _old("round") + "\ntemplate <> int tl_round<double>(double v);",
        "template <> int tl_round<double>(double v) { return (int)v; }",
        kinds="FUNC_ADDED FUNCTION_TEMPLATE_SPECIALIZATION_ADDED",
    ),
    _edit(
        "tmpl_function_specialization_removed",
        "specialization_removed",
        "hash",
        "breaks",
        "differs",
        "The old client imports tl_hash<int>; a rebuilt one instantiates the primary",
        "template <class T> int tl_hash(T v) { return (int)v; }",
        "",
        any_of=_UNEXPORTED,
    ),
    _edit(
        "tmpl_argument_type_renamed",
        "argument_renamed",
        "pen",
        "breaks",
        "rejects",
        f"{_MANGLED}, TlRed among them",
        _old("pen").replace("TlRed", "TlCrimson"),
        _source("pen").replace("TlRed", "TlCrimson"),
        any_of=("TYPE_REMOVED TAG_TYPE_RENAMED FUNC_REMOVED FUNC_PARAMS_CHANGED",),
    ),
    _edit(
        "tmpl_variable_template_changed",
        "variable_template_changed",
        "width",
        "keeps",
        "differs",
        "The value is a constant expression baked into the client",
        "template <class T> constexpr int tl_width = 8 * (int)sizeof(T);",
        any_of=("CONSTANT_CHANGED VARIABLE_TEMPLATE_PATTERN_CHANGED",),
    ),
    _edit(
        "tmpl_member_template_added",
        "member_template_added",
        "sink",
        "keeps",
        "accepts",
        _ADDED,
        _old("sink").replace(
            "int seed;", "template <class T> int skip(T v) { return (int)v; } int seed;"
        ),
        kinds="FUNC_ADDED",
    ),
    _edit(
        "tmpl_member_template_removed",
        "member_template_removed",
        "sink",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; a rebuilt one finds no member of that name",
        _old("sink").replace(
            "template <class T> int peek(T v) const { return (int)v - seed; } ", ""
        ),
        kinds="INLINE_FUNCTION_REMOVED",
    ),
    _edit(
        "tmpl_class_member_removed",
        "class_template_member_removed",
        "stack",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; a rebuilt one finds no member of that name",
        "template <class T> struct TlStack { T top; T peek() const { return top; } };",
        kinds="INLINE_FUNCTION_REMOVED",
    ),
    _edit(
        "tmpl_class_layout_grew",
        "class_template_layout_changed",
        "gauge",
        "breaks",
        "accepts",
        "TlGauge<int> keeps its name while level moves behind the new field",
        "template <class T> struct TlGauge { long stamp; T level; };\n"
        "int tl_level(const TlGauge<int> *g);",
        kinds="TYPE_SIZE_CHANGED",
    ),
    _edit(
        "tmpl_alias_template_added",
        "alias_template_added",
        "cell",
        "keeps",
        "accepts",
        _ADDED,
        _old("cell") + "\ntemplate <class T> using TlConstCell = const T *;",
        kinds="TYPEDEF_ADDED",
    ),
    _edit(
        "tmpl_alias_template_removed",
        "alias_template_removed",
        "cell",
        "keeps",
        "rejects",
        "An alias has no symbol; a rebuilt client finds no such name",
        "",
        kinds="TYPEDEF_REMOVED",
    ),
    _edit(
        "tmpl_alias_template_retargeted",
        "alias_template_changed",
        "cell",
        "keeps",
        "rejects",
        "An alias has no symbol; the rebuilt client writes through const int *",
        "template <class T> using TlCell = const T *;",
        kinds="TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "tmpl_alias_template_remangles",
        "alias_template_changed",
        "handle",
        "breaks",
        "accepts",
        "An alias is mangled as its target: Pi becomes PKi",
        "template <class T> using TlHandle = const T *;\nint tl_deref(TlHandle<int> h);",
        "int tl_deref(const int *h) { return *h; }",
        any_of=("TYPEDEF_BASE_CHANGED FUNC_PARAMS_CHANGED",),
    ),
    _edit(
        "tmpl_instantiation_declared_extern",
        "extern_template_added",
        "pool",
        "keeps",
        "accepts",
        f"{_OWN_COPY}; a rebuilt one imports the library's",
        _old("pool") + "\nextern template struct TlPool<int>;",
        "template struct TlPool<int>;",
        kinds="FUNC_ADDED",
    ),
    _edit(
        "tmpl_instantiation_added",
        "instantiation_added",
        "bank",
        "keeps",
        "accepts",
        "One more exported specialization; the old imports are still served",
        _old("bank") + "\nextern template struct TlBank<long>;",
        "template struct TlBank<int>;\ntemplate struct TlBank<long>;",
        kinds="FUNC_ADDED",
    ),
    _edit(
        "tmpl_instantiation_dropped",
        "instantiation_dropped",
        "bank",
        "breaks",
        "rejects",
        "The header still promises an instantiation nothing defines",
        None,
        "",
        any_of=_UNEXPORTED,
    ),
    _edit(
        "tmpl_extern_declaration_removed",
        "extern_template_removed",
        "bank",
        "keeps",
        "accepts",
        "The library still exports what an old client imports",
        "template <class T> struct TlBank { T held; "
        "T take(T v) { return held + v; } };",
    ),
    _edit(
        "tmpl_extern_template_withdrawn",
        "extern_template_removed",
        "bank",
        "breaks",
        "accepts",
        "An old client imports TlBank<int>::take; a rebuilt one instantiates it",
        "template <class T> struct TlBank { T held; "
        "T take(T v) { return held + v; } };",
        "",
        any_of=_UNEXPORTED,
    ),
    _edit(
        "tmpl_deduction_guide_retargeted",
        "deduction_guide_changed",
        "wrap",
        "keeps",
        "differs",
        "The guide picks the class a rebuilt client writes without arguments",
        "template <class T> struct TlWrap { T value; };\nTlWrap(int) -> TlWrap<long>;",
        kinds="DEDUCTION_GUIDE_SET_CHANGED",
    ),
    _edit(
        "concept_declared",
        "concept/concept_added",
        "sized",
        "keeps",
        "accepts",
        _ADDED,
        _old("sized") + "\ntemplate <class T> concept TlLarge = sizeof(T) >= 16;",
        kinds="CONCEPT_ADDED",
    ),
    _edit(
        "concept_withdrawn",
        "concept/concept_removed",
        "sized",
        "keeps",
        "rejects",
        "A concept has no symbol; a rebuilt client finds no such name",
        "",
        kinds="CONCEPT_REMOVED",
    ),
    _edit(
        "concept_excludes_client_type",
        "concept/concept_tightened",
        "small",
        "keeps",
        "rejects",
        f"{_OWN_COPY}; its long long no longer satisfies the constraint",
        "template <class T> concept TlSmall = sizeof(T) <= 4;\n"
        "template <TlSmall T> int tl_pack(T v) { return (int)v; }",
        kinds="CONCEPT_TIGHTENED",
    ),
    _edit(
        "constraint_admits_more",
        "concept/concept_relaxed",
        "wide",
        "keeps",
        "accepts",
        "Every type the old constraint accepted still satisfies it; a client "
        "that tests the constraint with a narrower type now sees true",
        "template <class T> requires (sizeof(T) >= 2)\n"
        "int tl_pad(T v) { return (int)v; }",
        kinds="CONCEPT_CONSTRAINT_CHANGED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
)

FAMILIES: tuple[Family, ...] = (Family("cxx_templates", "tl", "c++", FIXTURES, EDITS),)
