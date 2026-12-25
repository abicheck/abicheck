"""Member functions: one fixture class per edit, the primary construct of a
C++ header. The matching proofs are ``AbiLean.ApiBasis.Methods``."""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Family, Fixture


def _cls(decls: str, name: str = "MeCalc") -> str:
    return f"class {name} {{ public: {name}() : seed(1) {{}} {decls} int seed; }};"


def _one(decl: str, body: str, client: str, name: str) -> Fixture:
    return Fixture("method", _cls(decl, name), client, body.replace("MeCalc", name))


# Each fixture has its own class, so one edit touches one class.
_GET = "int get(int v);"
_GET_BODY = "int MeCalc::get(int v) { return seed + v; }"


def _get(name: str) -> Fixture:
    return _one(_GET, _GET_BODY, f"{name} o; r += o.get(3);", name)


def _edit(
    name: str,
    cls: str,
    fixture: str,
    old: str,
    rebuilt: str,
    why: str,
    decl: str,
    body: str | None = None,
    kinds: str = "",
    verdict_max: str | None = None,
) -> ApiEdit:
    owner = _OWNER[fixture]
    return ApiEdit(
        name,
        (f"method/{cls}",),
        fixture,
        old,
        rebuilt,
        why,
        header=_cls(decl, owner),
        source=None if body is None else body.replace("MeCalc", owner),
        kinds=tuple(kinds.split()),
        verdict_max=verdict_max,
    )


#: A class that a member function returns by value.
_OBJECT = "struct MeVal {{ int v; }}; {}"

_OWNER = {
    "get": "MeGet",
    "put": "MePut",
    "sum": "MeSum",
    "mix": "MeMix",
    "const": "MeConst",
    "static": "MeStatic",
    "noexcept": "MeNoe",
    "inline": "MeInl",
    "constexpr": "MeCx",
    "template": "MeTmp",
    "private": "MePriv",
    "reference": "MeRef",
    "object": "MeObj",
}

FIXTURES: dict[str, Fixture] = {
    "get": _get("MeGet"),
    "put": _one(
        "int put(int v, int step = 5);",
        "int MeCalc::put(int v, int step) { return seed + v * step; }",
        "MePut o; r += o.put(3);",
        "MePut",
    ),
    "sum": _one(
        "int sum(int *v);",
        "int MeCalc::sum(int *v) { return seed + *v; }",
        "MeSum o; int v = 4; r += o.sum(&v);",
        "MeSum",
    ),
    "mix": _one(
        "int mix(int v); int mix(const char *s);",
        "int MeCalc::mix(int v) { return seed + v; }\n"
        "int MeCalc::mix(const char *s) { return seed + s[0]; }",
        'MeMix o; r += o.mix(3) + o.mix("a");',
        "MeMix",
    ),
    "const": _one(
        "int get(int v) const;",
        "int MeCalc::get(int v) const { return seed + v; }",
        "const MeConst o; r += o.get(3);",
        "MeConst",
    ),
    "static": _one(
        "static int get(int v);",
        "int MeCalc::get(int v) { return 7 + v; }",
        "r += MeStatic::get(3);",
        "MeStatic",
    ),
    "noexcept": _one(
        "int get(int v) noexcept;",
        "int MeCalc::get(int v) noexcept { return seed + v; }",
        "MeNoe o; r += o.get(3) + noexcept(o.get(3));",
        "MeNoe",
    ),
    "reference": _one(
        "const int &at(int v);",
        "const int &MeCalc::at(int v) { static int out; return out = seed + v; }",
        "MeRef o; r += o.at(3);",
        "MeRef",
    ),
    "object": Fixture(
        "method",
        _OBJECT.format(_cls("MeVal make(int v);", "MeObj")),
        "MeObj o; MeVal &&made = o.make(3); r += made.v;",
        "MeVal MeObj::make(int v) { MeVal out = {seed + v}; return out; }",
    ),
    "inline": _one(
        "int twice(int v) { return 2 * v + seed; }",
        "",
        "MeInl o; r += o.twice(3);",
        "MeInl",
    ),
    "constexpr": Fixture(
        "method",
        "struct MeCx { constexpr int twice(int v) const { return 2 * v; } };",
        "constexpr int c = MeCx().twice(3); r += c;",
    ),
    "template": _one(
        "template <class T> int same(T v) { return (int)v + seed; }",
        "",
        "MeTmp o; r += o.same(3) + o.same<int>(3);",
        "MeTmp",
    ),
    "private": Fixture(
        "method",
        "class MePriv { public: int open(int v); private: int hidden(int v); };",
        "MePriv o; r += o.open(3);",
        "int MePriv::open(int v) { return hidden(v); }\n"
        "int MePriv::hidden(int v) { return v + 2; }",
    ),
}

_MANGLED = "The Itanium name holds the class, the name and the parameter types"

EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "method_added_beside",
        "method_added",
        "get",
        "keeps",
        "accepts",
        "A new member function adds an export; no old symbol moves",
        _GET + " int extra(int v);",
        _GET_BODY + "\nint MeCalc::extra(int v) { return v; }",
        "FUNC_ADDED",
    ),
    _edit(
        "method_dropped",
        "method_removed",
        "get",
        "breaks",
        "rejects",
        "The symbol an old client imports is gone, and so is the name",
        "",
        "",
        "FUNC_REMOVED",
    ),
    _edit(
        "method_renamed_plain",
        "method_renamed",
        "get",
        "breaks",
        "rejects",
        f"{_MANGLED}: a new name is another symbol",
        "int fetch(int v);",
        "int MeCalc::fetch(int v) { return seed + v; }",
        kinds="FUNC_REMOVED",
    ),
    ApiEdit(
        "method_private_added",
        ("method/nonpublic_method_added",),
        "private",
        "keeps",
        "accepts",
        "No client can name a private member function",
        header="class MePriv { public: int open(int v); "
        "private: int hidden(int v); int more(int v); };",
        source=FIXTURES["private"].source
        + "\nint MePriv::more(int v) { return v + 3; }",
    ),
    ApiEdit(
        "method_private_dropped",
        ("method/nonpublic_method_removed",),
        "private",
        "keeps",
        "accepts",
        "Only the class's own out-of-line members could import a private function",
        header="class MePriv { public: int open(int v); };",
        source="int MePriv::open(int v) { return v + 2; }",
    ),
    _edit(
        "method_overload_added",
        "overload_added",
        "get",
        "keeps",
        "accepts",
        "An overload of another arity is not viable for any old call; a client "
        "that takes &MeGet::get now has two candidates, hence the risk ceiling",
        _GET + " int get(int v, int w);",
        _GET_BODY + "\nint MeCalc::get(int v, int w) { return v + w; }",
        kinds="FUNC_ADDED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "method_overload_added_tied",
        "overload_added",
        "get",
        "keeps",
        "rejects",
        "The old symbol stays; get(3) matches both overloads exactly, and a "
        "default argument does not rank them ([over.match.best])",
        _GET + " int get(int v, int w = 1);",
        _GET_BODY + "\nint MeCalc::get(int v, int w) { return v + w; }",
        kinds="OVERLOAD_AMBIGUITY_INTRODUCED",
    ),
    _edit(
        "method_overload_dropped",
        "overload_removed",
        "mix",
        "breaks",
        "rejects",
        "The client's const char * call has neither a symbol nor a viable overload",
        "int mix(int v);",
        "int MeCalc::mix(int v) { return seed + v; }",
        kinds="FUNC_REMOVED",
    ),
    _edit(
        "method_param_added",
        "param_added",
        "get",
        "breaks",
        "rejects",
        f"{_MANGLED}, and the old call lacks an argument",
        "int get(int v, int w);",
        "int MeCalc::get(int v, int w) { return seed + v + w; }",
        kinds="FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "method_param_added_defaulted",
        "param_added_defaulted",
        "get",
        "breaks",
        "accepts",
        f"{_MANGLED}; a default argument only helps a rebuilt caller",
        "int get(int v, int w = 0);",
        "int MeCalc::get(int v, int w) { return seed + v + w; }",
        kinds="FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "method_param_removed",
        "param_removed",
        "get",
        "breaks",
        "rejects",
        f"{_MANGLED}, and the old call has an argument too many",
        "int get();",
        "int MeCalc::get() { return seed + 3; }",
        kinds="FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "method_param_retyped",
        "param_retyped",
        "get",
        "breaks",
        "accepts",
        f"{_MANGLED}; int converts to long in a rebuilt call",
        "int get(long v);",
        "int MeCalc::get(long v) { return seed + (int)v; }",
        kinds="FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "method_param_to_reference",
        "param_reference_change",
        "get",
        "breaks",
        "accepts",
        f"{_MANGLED}; const int & binds the old argument after a rebuild",
        "int get(const int &v);",
        "int MeCalc::get(const int &v) { return seed + v; }",
        kinds="FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "method_param_pointee_const",
        "param_pointee_cv",
        "sum",
        "breaks",
        "accepts",
        f"{_MANGLED}, a pointee's const included; int * converts after a rebuild",
        "int sum(const int *v);",
        "int MeCalc::sum(const int *v) { return seed + *v; }",
        kinds="FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "method_param_renamed",
        "param_renamed",
        "get",
        "keeps",
        "accepts",
        "A parameter name is in neither the symbol nor the call; a binding "
        "generator that keys on it is the taxonomy's stated risk",
        "int get(int value);",
        kinds="PARAM_RENAMED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "method_default_added",
        "default_argument_added",
        "get",
        "keeps",
        "accepts",
        "A default argument is not mangled and every old call still passes one",
        "int get(int v = 1);",
        kinds="PARAM_DEFAULT_VALUE_ADDED",
    ),
    _edit(
        "method_default_removed",
        "default_argument_removed",
        "put",
        "keeps",
        "rejects",
        "The old binary passes the default itself; a rebuilt call lacks it",
        "int put(int v, int step);",
        kinds="PARAM_DEFAULT_VALUE_REMOVED",
    ),
    _edit(
        "method_default_changed",
        "default_argument_changed",
        "put",
        "keeps",
        "differs",
        "The caller supplies the default: only a rebuilt client passes the new one",
        "int put(int v, int step = 6);",
        kinds="PARAM_DEFAULT_VALUE_CHANGED",
    ),
    _edit(
        "method_return_retyped",
        "return_retyped",
        "get",
        "breaks",
        "accepts",
        "The return type is not mangled: the old call reads eax, the result is in xmm0",
        "double get(int v);",
        "double MeCalc::get(int v) { double out = seed; return out + v; }",
        "FUNC_RETURN_CHANGED",
    ),
    _edit(
        "method_return_to_reference",
        "return_cv_ref_change",
        "get",
        "breaks",
        "accepts",
        "The return type is not mangled: the old call reads an address as the value",
        "const int &get(int v);",
        "const int &MeCalc::get(int v) { static int out; return out = seed + v; }",
        "FUNC_RETURN_CHANGED",
    ),
    _edit(
        "method_return_reference_to_pointer",
        "return_cv_ref_change",
        "reference",
        "keeps",
        "rejects",
        "A reference is returned as a pointer: the old call reads the same "
        "address, and a rebuilt client adds a pointer to an int",
        "const int *at(int v);",
        "const int *MeCalc::at(int v) { static int out; out = seed + v; return &out; }",
        "FUNC_RETURN_CHANGED",
    ),
    ApiEdit(
        "method_return_object_const",
        ("method/return_cv_ref_change",),
        "object",
        "keeps",
        "rejects",
        "const on a returned class is in neither the symbol nor the call; the "
        "client's MeVal && cannot bind a const object ([dcl.init.ref])",
        header=_OBJECT.format(_cls("const MeVal make(int v);", "MeObj")),
        source="const MeVal MeObj::make(int v) "
        "{ MeVal out = {seed + v}; return out; }",
        kinds=("FUNC_RETURN_CHANGED",),
    ),
    _edit(
        "method_const_added",
        "const_added",
        "get",
        "breaks",
        "accepts",
        "A member function's const is mangled (K)",
        "int get(int v) const;",
        "int MeCalc::get(int v) const { return seed + v; }",
        kinds="FUNC_CV_CHANGED",
    ),
    _edit(
        "method_const_removed",
        "const_removed",
        "const",
        "breaks",
        "rejects",
        "The K leaves the symbol, and a const object has no viable function",
        _GET,
        _GET_BODY,
        kinds="FUNC_CV_CHANGED",
    ),
    _edit(
        "method_lost_static",
        "static_removed",
        "static",
        "breaks",
        "rejects",
        "The symbol stays and the function now expects an object pointer",
        _GET,
        "int MeCalc::get(int v) { return 7 + v; }",
        kinds="FUNC_STATIC_CHANGED",
    ),
    _edit(
        "method_noexcept_gained",
        "noexcept_added",
        "get",
        "keeps",
        "accepts",
        "noexcept is not in a function's own symbol",
        "int get(int v) noexcept;",
        "int MeCalc::get(int v) noexcept { return seed + v; }",
        kinds="FUNC_NOEXCEPT_ADDED",
    ),
    _edit(
        "method_noexcept_dropped",
        "noexcept_removed",
        "noexcept",
        "keeps",
        "differs",
        "The symbol stays; a client that reads noexcept(o.get(3)) takes the "
        "other branch after a rebuild",
        _GET,
        _GET_BODY,
        kinds="FUNC_NOEXCEPT_REMOVED",
    ),
    _edit(
        "method_became_inline",
        "became_inline",
        "get",
        "breaks",
        "accepts",
        "The library no longer emits the definition an old client imports",
        "int get(int v) { return seed + v; }",
        "",
        kinds="FUNC_BECAME_INLINE",
    ),
    _edit(
        "method_became_out_of_line",
        "became_out_of_line",
        "inline",
        "keeps",
        "accepts",
        "An old client carries its own copy of the inline body",
        "int twice(int v);",
        "int MeCalc::twice(int v) { return 2 * v + seed; }",
        kinds="FUNC_LOST_INLINE",
    ),
    _edit(
        "method_became_template",
        "became_template",
        "get",
        "breaks",
        "accepts",
        "A specialization has another symbol (I..E) and the client instantiates it",
        "template <class T> int get(T v) { return seed + (int)v; }",
        "",
        kinds="FUNC_REMOVED",
    ),
    _edit(
        "method_lost_template",
        "lost_template",
        "template",
        "keeps",
        "rejects",
        "An old client carries its own instantiation; same<int>(3) names only a "
        "template, so a client that spells the argument no longer compiles",
        "int same(int v);",
        "int MeCalc::same(int v) { return v + seed; }",
        kinds="FUNC_ADDED INLINE_FUNCTION_REMOVED",
    ),
    _edit(
        "method_type_respelled",
        "declaration_text_only",
        "get",
        "keeps",
        "accepts",
        "int32-style spelling of the same types: symbol, contract and call are equal",
        "typedef int Num; Num get(Num v);",
    ),
    ApiEdit(
        "method_constexpr_removed",
        ("method/constexpr_change",),
        "constexpr",
        "keeps",
        "rejects",
        "A constant expression may call only a constexpr function",
        header="struct MeCx { int twice(int v) const { return 2 * v; } };",
        kinds=("FUNC_CONSTEXPR_REMOVED",),
    ),
)

FAMILIES = (Family("cxx_methods", "me", "c++", FIXTURES, EDITS),)
