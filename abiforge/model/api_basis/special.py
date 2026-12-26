"""The API basis: constructors, destructors, assignment, conversions and operators.
The matching proofs are ``AbiLean.ApiBasis.Special``.

Each fixture has a class of its own, so an edit touches one class. A class
whose copy, move or destruction an edit makes non-trivial also has a function
that takes it by value: that is where the Itanium rule shows (3.1.1, a type
that is non-trivial for the purposes of calls is passed by reference).
"""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Family, Fixture

_SM, _OP = "special_member", "operator_function"

FIXTURES: dict[str, Fixture] = {
    # -- constructors
    "ctor": Fixture(
        _SM,
        "class SpTimer { public: SpTimer(int ms); int left() const; private: int ms_; };",
        "SpTimer o(4); r += o.left();",
        "SpTimer::SpTimer(int ms) : ms_(ms) {}\n"
        "int SpTimer::left() const { return ms_; }",
    ),
    "ctor_set": Fixture(
        _SM,
        "class SpConn { public: SpConn(int port); SpConn(const char *path); "
        "int port() const; private: int port_; };",
        'SpConn a(80); SpConn b("x"); r += a.port() + b.port();',
        "SpConn::SpConn(int port) : port_(port) {}\n"
        "SpConn::SpConn(const char *path) : port_(path[0]) {}\n"
        "int SpConn::port() const { return port_; }",
    ),
    "aggregate": Fixture(
        _SM,
        "struct SpSpan { int lo; int hi; };\nint sp_width(SpSpan s);",
        "SpSpan s = {2, 7}; r += sp_width(s);",
        "int sp_width(SpSpan s) { return s.hi - s.lo; }",
    ),
    "ctor_inline": Fixture(
        _SM,
        "class SpClock { public: SpClock(int hz) : hz_(hz) {} "
        "int hz() const { return hz_; } private: int hz_; };",
        "SpClock o(6); r += o.hz();",
    ),
    "ctor_noexcept": Fixture(
        _SM,
        "class SpGuard { public: SpGuard(int id) noexcept; int id; };",
        "SpGuard o(3); r += o.id + noexcept(SpGuard(3));",
        "SpGuard::SpGuard(int id) noexcept : id(id) {}",
    ),
    "default_ctor": Fixture(
        _SM,
        "class SpOpts { public: SpOpts(); int level = 3; };",
        "SpOpts o; r += o.level;",
        "SpOpts::SpOpts() {}",
    ),
    "default_ctor_inline": Fixture(
        _SM,
        "class SpConf { public: SpConf() : level(5) {} explicit SpConf(int level); "
        "int level; };",
        "SpConf o; r += o.level;",
        "SpConf::SpConf(int level) : level(level) {}",
    ),
    "brace_init": Fixture(
        _SM,
        "#include <initializer_list>\n"
        "class SpFill { public: SpFill(int n, int value); int sum() const; "
        "private: int sum_; };",
        "SpFill o{3, 4}; r += o.sum();",
        "SpFill::SpFill(int n, int value) : sum_(n * value) {}\n"
        "int SpFill::sum() const { return sum_; }",
    ),
    # -- copy, move, assignment
    "copy_implicit": Fixture(
        _SM,
        "class SpLease { public: explicit SpLease(int id); int id; };",
        "SpLease a(5); SpLease b = a; r += b.id;",
        "SpLease::SpLease(int id) : id(id) {}",
    ),
    "copy_declared": Fixture(
        _SM,
        "class SpName { public: SpName(int n); SpName(const SpName &other); "
        "SpName &operator=(const SpName &other); int n; };",
        "SpName a(2); SpName b = a; b = a; "
        "SpName c(static_cast<SpName &&>(a)); r += b.n + c.n;",
        "SpName::SpName(int n) : n(n) {}\n"
        "SpName::SpName(const SpName &other) : n(other.n) {}\n"
        "SpName &SpName::operator=(const SpName &other) { n = other.n; return *this; }",
    ),
    "copy_by_value": Fixture(
        _SM,
        "class SpPair { public: SpPair(int a, int b); int a; int b; };\n"
        "int sp_total(SpPair p);",
        "SpPair p(3, 4); r += sp_total(p);",
        "SpPair::SpPair(int a, int b) : a(a), b(b) {}\n"
        "int sp_total(SpPair p) { return p.a + p.b; }",
    ),
    "move_only": Fixture(
        _SM,
        "class SpOwner { public: explicit SpOwner(int id); SpOwner(SpOwner &&other); "
        "int id; };",
        "SpOwner a(9); SpOwner b(static_cast<SpOwner &&>(a)); r += b.id;",
        "SpOwner::SpOwner(int id) : id(id) {}\n"
        "SpOwner::SpOwner(SpOwner &&other) : id(other.id) { other.id = 0; }",
    ),
    "assign_implicit": Fixture(
        _SM,
        "class SpCell { public: SpCell(int v); int v; };\nint sp_read(SpCell c);",
        "SpCell a(1); SpCell b(8); a = b; r += sp_read(a);",
        "SpCell::SpCell(int v) : v(v) {}\nint sp_read(SpCell c) { return c.v; }",
    ),
    # -- destruction
    "no_dtor": Fixture(
        _SM,
        "struct SpToken { int id; };\nint sp_spend(SpToken t);",
        "SpToken t = {4}; r += sp_spend(t);",
        "int sp_spend(SpToken t) { return t.id; }",
    ),
    "no_dtor_by_ref": Fixture(
        _SM,
        "struct SpBadge { int id; };\nint sp_show(const SpBadge &b);",
        "SpBadge b = {4}; r += sp_show(b);",
        "int sp_show(const SpBadge &b) { return b.id; }",
    ),
    "dtor": Fixture(
        _SM,
        "class SpFile { public: explicit SpFile(int fd); ~SpFile(); int fd; };",
        "{ SpFile f(3); r += f.fd; }",
        "SpFile::SpFile(int fd) : fd(fd) {}\nSpFile::~SpFile() { fd = -1; }",
    ),
    # -- conversions
    "no_conversion": Fixture(
        _SM,
        "class SpCents { public: explicit SpCents(int n); int raw() const; "
        "private: int n_; };",
        "SpCents c(25); r += c.raw();",
        "SpCents::SpCents(int n) : n_(n) {}\nint SpCents::raw() const { return n_; }",
    ),
    "conversion": Fixture(
        _SM,
        "class SpMeter { public: explicit SpMeter(int n); operator int() const; "
        "private: int n_; };",
        "SpMeter m(12); int n = m; r += n;",
        "SpMeter::SpMeter(int n) : n_(n) {}\n"
        "SpMeter::operator int() const { return n_; }",
    ),
    # -- operators
    "free_operator": Fixture(
        _OP,
        "struct SpVec { int x; int y; };\n"
        "SpVec operator+(const SpVec &a, const SpVec &b);\n"
        "SpVec operator-(const SpVec &a, const SpVec &b);",
        "SpVec a = {1, 2}; SpVec b = {3, 4}; r += (a + b).x + (b - a).y;",
        "SpVec operator+(const SpVec &a, const SpVec &b) "
        "{ SpVec r = {a.x + b.x, a.y + b.y}; return r; }\n"
        "SpVec operator-(const SpVec &a, const SpVec &b) "
        "{ SpVec r = {a.x - b.x, a.y - b.y}; return r; }",
    ),
    "member_operator": Fixture(
        _OP,
        "class SpIter { public: explicit SpIter(int at); SpIter &operator++(); "
        "int operator*() const; private: int at_; };",
        "SpIter i(6); ++i; r += *i;",
        "SpIter::SpIter(int at) : at_(at) {}\n"
        "SpIter &SpIter::operator++() { ++at_; return *this; }\n"
        "int SpIter::operator*() const { return at_; }",
    ),
    "member_equality": Fixture(
        _OP,
        "struct SpTag { int id; bool operator==(const SpTag &other) const; };",
        "SpTag a = {1}; SpTag b = {1}; r += (a == b) ? 5 : 6;",
        "bool SpTag::operator==(const SpTag &other) const { return id == other.id; }",
    ),
    "free_equality": Fixture(
        _OP,
        "struct SpKey { int id; };\nbool operator==(const SpKey &a, const SpKey &b);",
        "SpKey a = {1}; SpKey b = {2}; r += (a == b) ? 5 : 6;",
        "bool operator==(const SpKey &a, const SpKey &b) { return a.id == b.id; }",
    ),
    "relational": Fixture(
        _OP,
        "#include <compare>\n"
        "struct SpVersion { int major_; int minor_; "
        "bool operator<(const SpVersion &o) const; "
        "bool operator>(const SpVersion &o) const; };",
        "SpVersion a = {1, 2}; SpVersion b = {1, 3}; r += (a < b) + 2 * (a > b);",
        "bool SpVersion::operator<(const SpVersion &o) const "
        "{ return major_ < o.major_ || (major_ == o.major_ && minor_ < o.minor_); }\n"
        "bool SpVersion::operator>(const SpVersion &o) const { return o < *this; }",
        since=202002,
    ),
    "allocated": Fixture(
        _OP,
        "class SpNode { public: explicit SpNode(int v); int v; };\n"
        "int sp_visit(const SpNode *n);",
        "SpNode *n = new SpNode(7); r += sp_visit(n); delete n;",
        "SpNode::SpNode(int v) : v(v) {}\nint sp_visit(const SpNode *n) { return n->v; }",
    ),
}

_Sub = tuple[str, str] | None


def _swap(text: str, sub: _Sub) -> str | None:
    if sub is None:
        return None
    old, new = sub
    if old and text.count(old) != 1:
        raise ValueError(f"{old!r} is not one place of {text!r}")
    return text.replace(old, new) if old else f"{text}\n{new}"


def _edit(
    name: str,
    cls: str,
    fixture: str,
    old: str,
    rebuilt: str,
    why: str,
    header: _Sub,
    source: _Sub = None,
    kinds: str = "",
    any_of: str = "",
    verdict_min: str | None = None,
    verdict_max: str | None = None,
) -> ApiEdit:
    """An edit written as replacements; an empty old text appends."""
    f = FIXTURES[fixture]
    return ApiEdit(
        name,
        (f"{f.construct}/{cls}",),
        fixture,
        old,
        rebuilt,
        why,
        header=_swap(f.header, header),
        source=_swap(f.source, source),
        kinds=tuple(kinds.split()),
        any_of=(tuple(any_of.split()),) if any_of else (),
        verdict_min=verdict_min,
        verdict_max=verdict_max,
    )


_MANGLED = "A constructor's symbol (C1, C2) holds its parameter types"
_INDIRECT = (
    "the type is non-trivial for the purposes of calls now, so a by-value "
    "argument moves from a register to memory while the symbol stays"
)

CTOR_EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "ctor_overload_added_beside",
        "ctor_overload_added",
        "ctor",
        "keeps",
        "accepts",
        "A constructor of another arity adds C1 and C2 and is not viable for any old call",
        ("SpTimer(int ms);", "SpTimer(int ms); SpTimer(int ms, int count);"),
        ("", "SpTimer::SpTimer(int ms, int count) : ms_(ms * count) {}"),
        "FUNC_ADDED",
    ),
    _edit(
        "ctor_first_declared",
        "ctor_first_added",
        "aggregate",
        "keeps",
        "rejects",
        "A class with a user-declared constructor is no aggregate ([dcl.init.aggr]); "
        "the old client stored the members itself and layout and passing stay",
        ("{ int lo;", "{ explicit SpSpan(int hi); int lo;"),
        ("", "SpSpan::SpSpan(int hi) : lo(0), hi(hi) {}"),
        "FUNC_ADDED",
    ),
    _edit(
        "ctor_first_default_declared",
        "ctor_first_added",
        "aggregate",
        "keeps",
        "rejects",
        "Any user-declared constructor ends aggregate initialization, the default "
        "one too: SpSpan s = {2, 7} finds no constructor of two arguments",
        ("{ int lo;", "{ SpSpan(); int lo;"),
        ("", "SpSpan::SpSpan() : lo(0), hi(0) {}"),
        any_of="FUNC_ADDED FUNC_LOST_INLINE",
    ),
    _edit(
        "ctor_dropped",
        "ctor_removed",
        "ctor_set",
        "breaks",
        "rejects",
        "The const char * call has neither a symbol nor a viable constructor",
        (" SpConn(const char *path);", ""),
        ("SpConn::SpConn(const char *path) : port_(path[0]) {}\n", ""),
        "FUNC_REMOVED",
    ),
    _edit(
        "ctor_param_required",
        "ctor_param_added",
        "ctor",
        "breaks",
        "rejects",
        f"{_MANGLED}, and the old call lacks an argument",
        ("SpTimer(int ms);", "SpTimer(int ms, int count);"),
        ("SpTimer(int ms) : ms_(ms)", "SpTimer(int ms, int count) : ms_(ms * count)"),
        "FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "ctor_param_defaulted",
        "ctor_param_added_defaulted",
        "ctor",
        "breaks",
        "accepts",
        f"{_MANGLED}; a default argument only helps a rebuilt caller",
        ("SpTimer(int ms);", "SpTimer(int ms, int count = 1);"),
        ("SpTimer(int ms) : ms_(ms)", "SpTimer(int ms, int count) : ms_(ms * count)"),
        "FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "ctor_param_widened",
        "ctor_param_retyped",
        "ctor",
        "breaks",
        "accepts",
        f"{_MANGLED}; int converts to long in a rebuilt call",
        ("SpTimer(int ms);", "SpTimer(long ms);"),
        ("SpTimer(int ms) : ms_(ms)", "SpTimer(long ms) : ms_((int)ms)"),
        "FUNC_PARAMS_CHANGED",
    ),
    _edit(
        "ctor_made_private",
        "ctor_access_narrowed",
        "ctor",
        "keeps",
        "rejects",
        "Access is not mangled; a rebuilt client may not call a private constructor",
        ("public: SpTimer(int ms);", "SpTimer(int ms); public:"),
        kinds="METHOD_ACCESS_CHANGED",
    ),
    _edit(
        "ctor_moved_inline",
        "ctor_became_inline",
        "ctor",
        "breaks",
        "accepts",
        "The library no longer emits the constructor an old client imports",
        ("SpTimer(int ms);", "SpTimer(int ms) : ms_(ms) {}"),
        ("SpTimer::SpTimer(int ms) : ms_(ms) {}\n", ""),
        "FUNC_BECAME_INLINE",
    ),
    _edit(
        "ctor_moved_out_of_line",
        "ctor_became_out_of_line",
        "ctor_inline",
        "keeps",
        "accepts",
        "An old client carries its own copy of the inline constructor",
        ("SpClock(int hz) : hz_(hz) {}", "SpClock(int hz);"),
        ("", "SpClock::SpClock(int hz) : hz_(hz) {}"),
        "FUNC_LOST_INLINE",
    ),
    _edit(
        "ctor_defaulted_in_class",
        "ctor_defaulted",
        "default_ctor",
        "breaks",
        "accepts",
        "A function defaulted on its first declaration is inline "
        "([dcl.fct.def.default]): the library stops emitting C1 and C2",
        ("SpOpts();", "SpOpts() = default;"),
        ("SpOpts::SpOpts() {}", ""),
        any_of="FUNC_REMOVED FUNC_BECAME_INLINE",
    ),
    _edit(
        "ctor_noexcept_gained",
        "ctor_noexcept_change",
        "ctor",
        "keeps",
        "accepts",
        "noexcept is not in a constructor's symbol",
        ("SpTimer(int ms);", "SpTimer(int ms) noexcept;"),
        ("SpTimer(int ms) :", "SpTimer(int ms) noexcept :"),
        "FUNC_NOEXCEPT_ADDED",
    ),
    _edit(
        "ctor_noexcept_dropped",
        "ctor_noexcept_change",
        "ctor_noexcept",
        "keeps",
        "differs",
        "noexcept is not in the symbol; a rebuilt noexcept(SpGuard(3)) is false",
        ("(int id) noexcept;", "(int id);"),
        ("(int id) noexcept :", "(int id) :"),
        "FUNC_NOEXCEPT_REMOVED",
    ),
    _edit(
        "ctor_param_respelled",
        "ctor_text_only",
        "ctor",
        "keeps",
        "accepts",
        "A typedef of the same type: symbol, contract and call are equal",
        ("SpTimer(int ms);", "typedef int Ms; SpTimer(Ms ms);"),
        ("SpTimer(int ms)", "SpTimer(Ms ms)"),
    ),
    _edit(
        "ctor_param_renamed",
        "ctor_text_only",
        "ctor",
        "keeps",
        "accepts",
        "A parameter name is in neither the symbol nor the call; a binding "
        "generator that keys on it is the taxonomy's stated risk",
        ("SpTimer(int ms);", "SpTimer(int millis);"),
        kinds="PARAM_RENAMED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "ctor_initializer_list_added",
        "initializer_list_ctor_added",
        "brace_init",
        "keeps",
        "differs",
        "List-initialization considers initializer_list constructors first "
        "([over.match.list]): a rebuilt SpFill{3, 4} calls the new one",
        (
            "SpFill(int n, int value);",
            "SpFill(int n, int value); SpFill(std::initializer_list<int> values);",
        ),
        (
            "",
            "SpFill::SpFill(std::initializer_list<int> values) : sum_(0) "
            "{ for (int v : values) sum_ += v; }",
        ),
        "FUNC_ADDED INITIALIZER_LIST_CONSTRUCTOR_ADDED",
    ),
    _edit(
        "ctor_default_withdrawn",
        "default_ctor_lost",
        "default_ctor_inline",
        "keeps",
        "rejects",
        "An old client carries the inline default constructor; a rebuilt SpConf o; "
        "finds none that takes no argument",
        ("SpConf() : level(5) {} ", ""),
        any_of="FUNC_REMOVED INLINE_FUNCTION_REMOVED",
    ),
    _edit(
        "ctor_default_deleted",
        "default_ctor_lost",
        "default_ctor",
        "breaks",
        "rejects",
        "A deleted function has no definition to import and may not be called",
        ("SpOpts();", "SpOpts() = delete;"),
        ("SpOpts::SpOpts() {}", ""),
        any_of="FUNC_DELETED FUNC_REMOVED",
    ),
)

COPY_EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "copy_ctor_deleted",
        "copy_deleted",
        "copy_implicit",
        "keeps",
        "rejects",
        "The old client copies the members itself; a rebuilt copy names a deleted function",
        (" int id; }", " SpLease(const SpLease &) = delete; int id; }"),
        any_of="FUNC_DELETED INLINE_FUNCTION_REMOVED",
    ),
    _edit(
        "copy_ctor_definition_deleted",
        "copy_deleted",
        "copy_declared",
        "breaks",
        "rejects",
        "The library no longer defines the copy constructor an old client imports",
        ("SpName(const SpName &other);", "SpName(const SpName &other) = delete;"),
        ("SpName::SpName(const SpName &other) : n(other.n) {}\n", ""),
        any_of="FUNC_DELETED FUNC_REMOVED",
    ),
    _edit(
        "copy_ctor_made_user_provided",
        "copy_made_nontrivial",
        "copy_by_value",
        "breaks",
        "accepts",
        f"Itanium 3.1.1: {_INDIRECT}",
        ("SpPair(int a, int b);", "SpPair(int a, int b); SpPair(const SpPair &other);"),
        ("", "SpPair::SpPair(const SpPair &other) : a(other.a), b(other.b) {}"),
        "VALUE_ABI_TRAIT_CHANGED",
    ),
    _edit(
        "move_ctor_added",
        "move_added",
        "copy_declared",
        "keeps",
        "accepts",
        "An old client imports the copy constructor, still there; a rebuilt move "
        "takes the new one and yields the same value",
        (
            "SpName(const SpName &other);",
            "SpName(const SpName &other); SpName(SpName &&other) noexcept;",
        ),
        ("", "SpName::SpName(SpName &&other) noexcept : n(other.n) {}"),
        "FUNC_ADDED",
    ),
    _edit(
        "move_ctor_dropped",
        "move_removed",
        "move_only",
        "breaks",
        "accepts",
        "The import is gone; without the declared move the class gets implicit "
        "copy and move constructors ([class.copy.ctor]/8), so the source compiles",
        (" SpOwner(SpOwner &&other);", ""),
        ("\nSpOwner::SpOwner(SpOwner &&other) : id(other.id) { other.id = 0; }", ""),
        any_of="FUNC_REMOVED FUNC_BECAME_INLINE",
    ),
    _edit(
        "assignment_user_provided",
        "assignment_added",
        "assign_implicit",
        "keeps",
        "accepts",
        "Assignment is no part of the calls rule (Itanium 3.1.1), so sp_read keeps "
        "its register, and the old client assigned the member itself; a client "
        "that copies with memcpy lost std::is_trivially_copyable, hence the risk",
        ("SpCell(int v);", "SpCell(int v); SpCell &operator=(const SpCell &other);"),
        (
            "",
            "SpCell &SpCell::operator=(const SpCell &other) { v = other.v; return *this; }",
        ),
        any_of="FUNC_ADDED FUNC_LOST_INLINE",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "assignment_deleted",
        "assignment_removed",
        "assign_implicit",
        "keeps",
        "rejects",
        "The old client assigned the member itself; a rebuilt a = b names a "
        "deleted function",
        (
            "SpCell(int v);",
            "SpCell(int v); SpCell &operator=(const SpCell &) = delete;",
        ),
        any_of="FUNC_DELETED INLINE_FUNCTION_REMOVED",
    ),
    _edit(
        "assignment_made_private",
        "assignment_removed",
        "copy_declared",
        "keeps",
        "rejects",
        "Access is not mangled; a rebuilt b = a may not name a private operator=",
        (
            "SpName &operator=(const SpName &other); int n;",
            "int n; private: SpName &operator=(const SpName &other);",
        ),
        kinds="METHOD_ACCESS_CHANGED",
    ),
)

DTOR_EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "dtor_added_by_value",
        "dtor_added",
        "no_dtor",
        "breaks",
        "accepts",
        f"Itanium 3.1.1: {_INDIRECT}",
        ("{ int id; }", "{ ~SpToken(); int id; }"),
        ("", "SpToken::~SpToken() { id = 0; }"),
        "VALUE_ABI_TRAIT_CHANGED",
    ),
    _edit(
        "dtor_added_by_reference",
        "dtor_added",
        "no_dtor_by_ref",
        "keeps",
        "accepts",
        "No function takes or returns the class by value and layout stays; an old "
        "client does not run the new destructor on objects it made, and one that "
        "passes the class by value between its own modules is the risk",
        ("{ int id; }", "{ ~SpBadge(); int id; }"),
        ("", "SpBadge::~SpBadge() { id = 0; }"),
        any_of="FUNC_ADDED FUNC_LOST_INLINE",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "dtor_dropped",
        "dtor_removed",
        "dtor",
        "breaks",
        "accepts",
        "An implicit destructor has no symbol in the library, and D1 is imported",
        (" ~SpFile();", ""),
        ("\nSpFile::~SpFile() { fd = -1; }", ""),
        any_of="FUNC_REMOVED FUNC_BECAME_INLINE",
    ),
    _edit(
        "dtor_made_private",
        "dtor_access_narrowed",
        "dtor",
        "keeps",
        "rejects",
        "Access is not mangled; a variable of the class needs an accessible destructor",
        ("~SpFile(); int fd; }", "int fd; private: ~SpFile(); }"),
        kinds="METHOD_ACCESS_CHANGED",
    ),
)

CONVERSION_EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "conversion_operator_added",
        "conversion_added",
        "no_conversion",
        "keeps",
        "accepts",
        "A new export (cv i) no old call selects; an overload set with an int "
        "candidate now takes an SpCents too, hence the risk ceiling",
        ("int raw() const;", "int raw() const; operator int() const;"),
        ("", "SpCents::operator int() const { return n_; }"),
        "FUNC_ADDED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _edit(
        "conversion_operator_dropped",
        "conversion_removed",
        "conversion",
        "breaks",
        "rejects",
        "The import is gone and an SpMeter no longer converts to int",
        ("operator int() const; ", ""),
        ("\nSpMeter::operator int() const { return n_; }", ""),
        "FUNC_REMOVED",
    ),
    _edit(
        "conversion_operator_retyped",
        "conversion_retyped",
        "conversion",
        "breaks",
        "accepts",
        "The target type is the name (cv i to cv l); long converts on to int",
        ("operator int()", "operator long()"),
        ("operator int()", "operator long()"),
        "FUNC_REMOVED",
    ),
    _edit(
        "conversion_operator_made_explicit",
        "conversion_explicit_added",
        "conversion",
        "keeps",
        "rejects",
        "explicit is not mangled; int n = m; considers only converting functions "
        "([over.match.conv])",
        ("operator int()", "explicit operator int()"),
        kinds="CTOR_EXPLICIT_ADDED",
    ),
)

OPERATOR_EDITS: tuple[ApiEdit, ...] = (
    _edit(
        "free_operator_added",
        "operator_added",
        "free_operator",
        "keeps",
        "accepts",
        "A new export no old expression names: == was ill-formed for SpVec",
        ("", "bool operator==(const SpVec &a, const SpVec &b);"),
        (
            "",
            "bool operator==(const SpVec &a, const SpVec &b) "
            "{ return a.x == b.x && a.y == b.y; }",
        ),
        "FUNC_ADDED",
    ),
    _edit(
        "free_operator_dropped",
        "operator_removed",
        "free_operator",
        "breaks",
        "rejects",
        "The import is gone and b - a finds no operator",
        ("\nSpVec operator-(const SpVec &a, const SpVec &b);", ""),
        (
            "\nSpVec operator-(const SpVec &a, const SpVec &b) "
            "{ SpVec r = {a.x - b.x, a.y - b.y}; return r; }",
            "",
        ),
        "FUNC_REMOVED",
    ),
    _edit(
        "member_operator_added_beside",
        "member_operator_added",
        "member_operator",
        "keeps",
        "accepts",
        "A new export no old expression names: -- was ill-formed for SpIter",
        ("SpIter &operator++();", "SpIter &operator++(); SpIter &operator--();"),
        ("", "SpIter &SpIter::operator--() { --at_; return *this; }"),
        "FUNC_ADDED",
    ),
    _edit(
        "member_operator_dropped",
        "member_operator_removed",
        "member_operator",
        "breaks",
        "rejects",
        "The import is gone and ++i finds no operator",
        ("SpIter &operator++(); ", ""),
        ("SpIter &SpIter::operator++() { ++at_; return *this; }\n", ""),
        "FUNC_REMOVED",
    ),
    _edit(
        "member_operator_freed",
        "member_became_free",
        "member_equality",
        "breaks",
        "accepts",
        "_ZNK5SpTageqERKS_ becomes _ZeqRK5SpTagS1_; a == b finds the non-member "
        "([over.match.oper])",
        (
            " bool operator==(const SpTag &other) const; };",
            " };\nbool operator==(const SpTag &a, const SpTag &b);",
        ),
        (
            "bool SpTag::operator==(const SpTag &other) const { return id == other.id; }",
            "bool operator==(const SpTag &a, const SpTag &b) { return a.id == b.id; }",
        ),
        "FUNC_REMOVED",
    ),
    _edit(
        "free_operator_made_member",
        "free_became_member",
        "free_equality",
        "breaks",
        "accepts",
        "_ZeqRK5SpKeyS1_ becomes _ZNK5SpKeyeqERKS_; a == b finds the member",
        (
            "int id; };\nbool operator==(const SpKey &a, const SpKey &b);",
            "int id; bool operator==(const SpKey &other) const; };",
        ),
        (
            "bool operator==(const SpKey &a, const SpKey &b) { return a.id == b.id; }",
            "bool SpKey::operator==(const SpKey &other) const { return id == other.id; }",
        ),
        "FUNC_REMOVED",
    ),
    _edit(
        "relational_became_spaceship",
        "comparison_from_spaceship",
        "relational",
        "breaks",
        "accepts",
        "The lt and gt symbols are gone; a rebuilt a < b is rewritten to "
        "(a <=> b) < 0 ([over.match.oper]/3.4)",
        (
            "bool operator<(const SpVersion &o) const; "
            "bool operator>(const SpVersion &o) const;",
            "auto operator<=>(const SpVersion &o) const = default;",
        ),
        (FIXTURES["relational"].source, ""),
        "FUNC_REMOVED",
    ),
    _edit(
        "class_allocator_added",
        "allocation_function_change",
        "allocated",
        "keeps",
        "accepts",
        "An old client allocates and frees with the global pair, a rebuilt one with "
        "the class's, a static pool; no object crosses between the two",
        (
            "int v; }",
            "int v; static void *operator new(size_t n); "
            "static void operator delete(void *p); }",
        ),
        (
            "",
            "alignas(16) static char sp_pool[1024];\nstatic size_t sp_used;\n"
            "void *SpNode::operator new(size_t n) "
            "{ void *p = sp_pool + sp_used; sp_used += (n + 15) & ~size_t(15); return p; }\n"
            "void SpNode::operator delete(void *) {}",
        ),
        "FUNC_ADDED",
    ),
)

EDITS = CTOR_EDITS + COPY_EDITS + DTOR_EDITS + CONVERSION_EDITS + OPERATOR_EDITS

FAMILIES: tuple[Family, ...] = (Family("cxx_special", "sp", "c++", FIXTURES, EDITS),)
