"""Bases and virtual tables of the ``cxx_layout`` family."""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Fixture
from abiforge.model.api_basis.layout_edits import edit, swap

FIXTURES: dict[str, Fixture] = {}
_EDITS: list[ApiEdit] = []


# --- inheritance -----------------------------------------------------------

FIXTURES |= {
    "derived": Fixture(
        "inheritance",
        "struct LyBase { int kind; };\n"
        "struct LyExtra { int extra; };\n"
        "struct LyDerived : LyBase { int size; };\n"
        "void ly_derived_fill(LyDerived *d); int ly_base_kind(const LyBase *b);",
        "LyDerived v[2]; ly_derived_fill(&v[0]); ly_derived_fill(&v[1]); "
        "r += v[0].size + 10 * v[1].size + 100 * v[1].kind + ly_base_kind(&v[1]);",
        "void ly_derived_fill(LyDerived *d) { d->kind = 1; d->size = 2; }\n"
        "int ly_base_kind(const LyBase *b) { return b->kind; }",
    ),
    "virtual_base": Fixture(
        "inheritance",
        "struct LyRoot { int kind; };\n"
        "struct LyBranch : virtual LyRoot { int size; };\n"
        "void ly_branch_fill(LyBranch *d);",
        "LyBranch v; ly_branch_fill(&v); r += v.size + 10 * v.kind;",
        "void ly_branch_fill(LyBranch *d) { d->kind = 1; d->size = 2; }",
    ),
    "both": Fixture(
        "inheritance",
        "struct LyLeft { int left; };\nstruct LyRight { int right; };\n"
        "struct LyBoth : LyLeft, LyRight { int own; };\n"
        "void ly_both_fill(LyBoth *d); int ly_right_of(const LyRight *b);",
        "LyBoth v; ly_both_fill(&v); r += v.left + 10 * v.right + 100 * v.own"
        " + ly_right_of(&v);",
        "void ly_both_fill(LyBoth *d) { d->left = 1; d->right = 2; d->own = 3; }\n"
        "int ly_right_of(const LyRight *b) { return b->right; }",
    ),
    # Four padding bytes end the base even under LLP64, where long is 32 bits.
    "padded": Fixture(
        "inheritance",
        "struct LyPad { __INT64_TYPE__ a; int b; };\nstruct LyPadded : LyPad { int c; };\n"
        "void ly_padded_fill(LyPadded *d);",
        "LyPadded v{}; ly_padded_fill(&v); r += v.b + 10 * v.c;",
        "void ly_padded_fill(LyPadded *d) { d->a = 1; d->b = 2; d->c = 3; }",
    ),
}

_ABI2 = "Itanium C++ ABI 2.4: "

_EDITS += [
    edit(
        "used_base_added",
        "inheritance/base_add_nonvirtual",
        "derived",
        "breaks/accepts",
        _ABI2 + "the members follow the bases, so the new base moves them",
        swap(
            FIXTURES["derived"], ("LyDerived : LyBase", "LyDerived : LyBase, LyExtra")
        ),
        any_of="TYPE_BASE_CHANGED",
    ),
    edit(
        "used_base_removed",
        "inheritance/base_remove",
        "derived",
        "breaks/rejects",
        _ABI2 + "the members move to where the base was; the source uses the base",
        swap(
            FIXTURES["derived"],
            ("LyDerived : LyBase", "LyDerived"),
            ("d->kind = 1; ", ""),
        ),
        any_of="TYPE_BASE_CHANGED",
    ),
    edit(
        "used_virtual_base_added",
        "inheritance/base_add_virtual",
        "derived",
        "breaks/accepts",
        _ABI2 + "a virtual base gives the class a vptr, before everything else",
        swap(
            FIXTURES["derived"],
            ("LyDerived : LyBase", "LyDerived : LyBase, virtual LyExtra"),
        ),
        any_of="TYPE_BASE_CHANGED",
    ),
    edit(
        "used_base_became_virtual",
        "inheritance/base_became_virtual",
        "derived",
        "breaks/accepts",
        _ABI2 + "a virtual base is placed last and found through the vtable",
        swap(FIXTURES["derived"], ("LyDerived : LyBase", "LyDerived : virtual LyBase")),
        "BASE_CLASS_VIRTUAL_CHANGED",
    ),
    edit(
        "used_base_became_nonvirtual",
        "inheritance/base_became_nonvirtual",
        "virtual_base",
        "breaks/accepts",
        _ABI2 + "the vptr goes and the base takes its place",
        swap(FIXTURES["virtual_base"], ("virtual LyRoot", "LyRoot")),
        "BASE_CLASS_VIRTUAL_CHANGED",
    ),
    edit(
        "used_bases_reordered",
        "inheritance/base_reorder",
        "both",
        "breaks/accepts",
        _ABI2 + "bases are placed in declaration order",
        swap(
            FIXTURES["both"], ("LyBoth : LyLeft, LyRight", "LyBoth : LyRight, LyLeft")
        ),
        "BASE_CLASS_POSITION_CHANGED",
    ),
    edit(
        "used_base_grew",
        "inheritance/base_layout_changed",
        "derived",
        "breaks/accepts",
        _ABI2 + "a member of the derived class follows the whole base",
        swap(
            FIXTURES["derived"],
            ("LyBase { int kind; }", "LyBase { int kind; int more; }"),
        ),
        any_of="TYPE_SIZE_CHANGED",
    ),
    edit(
        "used_base_became_private",
        "inheritance/base_access_changed",
        "derived",
        "keeps/rejects",
        "[class.access.base]/4: the base is inaccessible; its place is the same",
        swap(
            FIXTURES["derived"],
            (
                "LyDerived : LyBase { int size; }",
                "LyDerived : private LyBase { int size; "
                "friend void ly_derived_fill(LyDerived *d); }",
            ),
        ),
        "BASE_CLASS_ACCESS_NARROWED",
    ),
    edit(
        "used_base_declared_destructor",
        "inheritance/base_layout_changed",
        "padded",
        "breaks/accepts",
        "Itanium C++ ABI 1.1: a class with a destructor of its own is no POD, so "
        "the derived member moves into its tail padding",
        (
            FIXTURES["padded"].header.replace("int b; };", "int b; ~LyPad(); };"),
            FIXTURES["padded"].source + "\nLyPad::~LyPad() {}",
        ),
        any_of="TYPE_SIZE_CHANGED|TYPE_FIELD_OFFSET_CHANGED",
        needs=("natural_layout", "wide_long"),
    ),
]

# --- virtual functions -----------------------------------------------------

_SERVICE = (
    "class LyService {{ public: LyService(); {} int seed; }};\n"
    "int ly_service_run(LyService *s); LyService *ly_service_make();"
)
_SERVICE_SOURCE = (
    "LyService::LyService() : seed(1) {{}}\n"
    "{}\n"
    "int ly_service_run(LyService *s) {{ return {}; }}\n"
    "LyService *ly_service_make() {{ return new {}(); }}"
)
_DTOR = "virtual ~LyService();"
_OPEN = "virtual int open(int v);"
_CLOSE = "virtual int close(int v);"
_STATUS = "int status(int v);"
_BODIES = {
    "~": "LyService::~LyService() {}",
    "open": "int LyService::open(int v) { return seed + v; }",
    "close": "int LyService::close(int v) { return seed + 2 * v; }",
    "status": "int LyService::status(int v) { return seed + 3 * v; }",
}
_RUN = "s->open(1) + 10 * s->close(2) + 100 * s->status(3)"


def _service(
    *decls: str,
    run: str = _RUN,
    make: str = "LyService",
    **bodies: str | None,
) -> tuple[str, str]:
    """The class with *decls*, a body for each function that is not pure, and
    a library function that calls them."""
    defs = {**_BODIES, **bodies}
    text = "\n".join(b for b in defs.values() if b)
    return (
        _SERVICE.format(" ".join(decls)),
        _SERVICE_SOURCE.format(text, run, make),
    )


_header, _source = _service(_DTOR, _OPEN, _STATUS, _CLOSE)
FIXTURES |= {
    # The client overrides one function, calls the base's version from it,
    # hands its object to the library and calls the library's object.
    "service": Fixture(
        "class_virtual",
        _header,
        "LyClientService c; r += ly_service_run(&c); LyService *s = ly_service_make(); "
        "r += 1000 * s->close(3) + s->status(4); delete s;",
        _source,
        "struct LyClientService : LyService {\n"
        "  int open(int v) override { return 50 + LyService::open(v); }\n};",
    ),
    # The client only calls: it derives nothing.
    "device": Fixture(
        "class_virtual",
        "class LyDevice { public: virtual int read(int v); virtual int write(int v); };\n"
        "LyDevice *ly_device();",
        "LyDevice *d = ly_device(); r += d->read(1) + 10 * d->write(2);",
        "int LyDevice::read(int v) { return v + 1; }\n"
        "int LyDevice::write(int v) { return v + 2; }\n"
        "static LyDevice s_device;\nLyDevice *ly_device() { return &s_device; }",
    ),
    "task": Fixture(
        "class_virtual",
        "class LyTask { public: ~LyTask(); virtual int run(int v); };\n"
        "int ly_task_run(LyTask *t);",
        "LyClientTask t; r += ly_task_run(&t);",
        "LyTask::~LyTask() {}\nint LyTask::run(int v) { return v; }\n"
        "int ly_task_run(LyTask *t) { return t->run(2); }",
        "struct LyClientTask : LyTask { int run(int v) override { return 5 * v; } };",
    ),
    "job": Fixture(
        "class_virtual",
        "class LyJob { public: virtual ~LyJob(); virtual int run(int v); };\n"
        "int ly_job_run(LyJob *t);",
        "LyClientJob t; r += ly_job_run(&t);",
        "LyJob::~LyJob() {}\nint LyJob::run(int v) { return v; }\n"
        "int ly_job_run(LyJob *t) { return t->run(2); }",
        "struct LyClientJob : LyJob { int run(int v) override { return 5 * v; } };",
    ),
    # Nothing in the library constructs one, so its vtable is there only
    # because of the key function.
    "plugin": Fixture(
        "class_virtual",
        "class LyPlugin { public: virtual int start(int v); int stop(int v); };",
        "LyPlugin p; LyPlugin &q = p; r += q.start(2) + q.stop(3);",
        "int LyPlugin::start(int v) { return 3 * v; }\n"
        "int LyPlugin::stop(int v) { return v; }",
    ),
    "plain": Fixture(
        "class_virtual",
        "struct LyPlain { int a; int get() const; };\nvoid ly_plain_fill(LyPlain *p);",
        "LyPlain v; ly_plain_fill(&v); r += v.a + 10 * v.get();",
        "int LyPlain::get() const { return a; }\n"
        "void ly_plain_fill(LyPlain *p) { p->a = 4; }",
    ),
    "poly": Fixture(
        "class_virtual",
        "struct LyPoly { virtual int get() const; int a; };\nvoid ly_poly_fill(LyPoly *p);",
        "LyPoly v; ly_poly_fill(&v); r += v.a + 10 * v.get();",
        "int LyPoly::get() const { return a; }\nvoid ly_poly_fill(LyPoly *p) { p->a = 4; }",
    ),
    # Both squares compute the same area; only where the function is differs.
    "square": Fixture(
        "class_virtual",
        "class LyShape { public: virtual ~LyShape(); virtual int area(); };\n"
        "class LySquare : public LyShape { public: int area() override; int side; };\n"
        "LyShape *ly_square();",
        "LySquare q; r += q.area(); LyShape *s = ly_square(); r += 10 * s->area(); "
        "delete s;",
        "LyShape::~LyShape() {}\nint LyShape::area() { return 4; }\n"
        "int LySquare::area() { return 4; }\n"
        "LyShape *ly_square() { return new LySquare(); }",
    ),
    "circle": Fixture(
        "class_virtual",
        "class LyFigure { public: virtual ~LyFigure(); virtual int area(); };\n"
        "class LyCircle : public LyFigure { public: int radius; };\n"
        "LyFigure *ly_circle();",
        "LyCircle q; r += q.area(); LyFigure *s = ly_circle(); r += 10 * s->area(); "
        "delete s;",
        "LyFigure::~LyFigure() {}\nint LyFigure::area() { return 4; }\n"
        "LyFigure *ly_circle() { return new LyCircle(); }",
    ),
    "step": Fixture(
        "class_virtual",
        "class LyStep { public: virtual ~LyStep(); virtual int next(int v) = 0; };\n"
        "int ly_step_twice(LyStep *s);",
        "LyClientStep c; r += ly_step_twice(&c);",
        "LyStep::~LyStep() {}\n"
        "int ly_step_twice(LyStep *s) { return s->next(s->next(1)); }",
        "struct LyClientStep : LyStep { int next(int v) override { return 3 * v; } };",
    ),
    # Only the client calls the function, through the base.
    "filter": Fixture(
        "class_virtual",
        "class LyFilter { public: virtual ~LyFilter(); virtual int accept(int v); };",
        "LyClientFilter c; LyFilter &f = c; r += f.accept(2);",
        "LyFilter::~LyFilter() {}\nint LyFilter::accept(int v) { return v; }",
        "struct LyClientFilter : LyFilter { int accept(int v) override { return 5 * v; } };",
    ),
    "clone": Fixture(
        "class_virtual",
        "class LyItem { public: virtual ~LyItem(); virtual LyItem *clone(); int id; };\n"
        "class LyNamed : public LyItem { public: LyItem *clone() override; int extra; };\n"
        "LyNamed *ly_named(int id);",
        "LyNamed *n = ly_named(5); LyItem *c = n->clone(); r += c->id; delete c; delete n;",
        "LyItem::~LyItem() {}\n"
        "LyItem *LyItem::clone() { LyItem *n = new LyItem(); n->id = id; return n; }\n"
        "LyItem *LyNamed::clone() "
        "{ LyNamed *n = new LyNamed(); n->id = id; n->extra = 0; return n; }\n"
        "LyNamed *ly_named(int id) "
        "{ LyNamed *n = new LyNamed(); n->id = id; n->extra = 0; return n; }",
    ),
    # LyPart is LyWork's second base: a LyWork * and its LyPart * differ.
    "work": Fixture(
        "class_virtual",
        "class LyPart { public: virtual ~LyPart(); int part; };\n"
        "class LyMaker { public: virtual ~LyMaker(); virtual LyPart *make(); };\n"
        "class LyWork : public LyMaker, public LyPart { public: LyWork();\n"
        "  virtual int load(int v); LyPart *make() override; };\n"
        "int ly_work_run(LyWork *w);",
        "LyClientWork c; r += ly_work_run(&c);",
        "LyPart::~LyPart() {}\nLyMaker::~LyMaker() {}\n"
        "LyPart *LyMaker::make() { return 0; }\n"
        "LyWork::LyWork() { part = 6; }\nint LyWork::load(int v) { return v; }\n"
        "LyPart *LyWork::make() { return this; }\n"
        "int ly_work_run(LyWork *w) { return w->load(2) + 10 * w->make()->part; }",
        "struct LyClientWork : LyWork { int load(int v) override { return 7 * v; } };",
    ),
    # The second base has a virtual function the client does not override.
    "craft": Fixture(
        "class_virtual",
        "class LyPiece { public: virtual ~LyPiece(); virtual int paint(int v); };\n"
        "class LyShaper { public: virtual ~LyShaper(); virtual int shape(int v); };\n"
        "class LyCraft : public LyShaper, public LyPiece { public: LyCraft();\n"
        "  virtual int load(int v); };\n"
        "int ly_craft_run(LyCraft *w);",
        "LyClientCraft c; r += ly_craft_run(&c);",
        "LyPiece::~LyPiece() {}\nint LyPiece::paint(int v) { return v; }\n"
        "LyShaper::~LyShaper() {}\nint LyShaper::shape(int v) { return v; }\n"
        "LyCraft::LyCraft() {}\nint LyCraft::load(int v) { return v; }\n"
        "int ly_craft_run(LyCraft *w) "
        "{ LyPiece *p = w; return w->load(2) + 100 * p->paint(3); }",
        "struct LyClientCraft : LyCraft { int load(int v) override { return 7 * v; } };",
    ),
    # Only the client makes one and calls it: its call names the function.
    "disc": Fixture(
        "class_virtual",
        "class LyRound { public: virtual ~LyRound(); virtual int area(); };\n"
        "class LyDisc : public LyRound { public: int radius; };",
        "LyDisc q; r += q.area();",
        "LyRound::~LyRound() {}\nint LyRound::area() { return 4; }",
    ),
}


def _virtual(
    name: str,
    cls: str,
    fixture: str,
    outcome: str,
    why: str,
    text: tuple[str | None, str | None],
    kinds: str = "",
    any_of: str = "",
    verdict_max: str | None = None,
) -> ApiEdit:
    return edit(
        name,
        f"class_virtual/{cls}",
        fixture,
        outcome,
        why,
        text,
        kinds,
        any_of,
        verdict_max,
    )


_ABI5 = "Itanium C++ ABI 2.5.2: "
_SLOTS = "TYPE_VTABLE_CHANGED|VTABLE_SLOT_COUNT_CHANGED|SYMBOL_SIZE_CHANGED"
#: A library that calls the new function but answers what it did before, so a
#: rebuilt client prints the same line.
_FLUSHING = f"s->flush(5) * 0 + {_RUN}"
_FLUSH_BODY = "int LyService::flush(int v) { return seed + 4 * v; }"

_EDITS += [
    _virtual(
        "derived_virtual_appended",
        "vfunc_appended",
        "service",
        "breaks/accepts",
        _ABI5 + "the client's own vtable ends before the slot the library calls",
        _service(
            _DTOR,
            _OPEN,
            _STATUS,
            _CLOSE,
            "virtual int flush(int v);",
            run=_FLUSHING,
            flush=_FLUSH_BODY,
        ),
        any_of=_SLOTS,
    ),
    _virtual(
        "derived_virtual_inserted",
        "vfunc_inserted",
        "service",
        "breaks/accepts",
        _ABI5 + "slots follow declaration order, so every later one moves",
        _service(
            _DTOR,
            "virtual int flush(int v);",
            _OPEN,
            _STATUS,
            _CLOSE,
            run=_FLUSHING,
            flush=_FLUSH_BODY,
        ),
        any_of=_SLOTS,
    ),
    _virtual(
        "second_base_virtual_appended",
        "vfunc_appended",
        "work",
        "breaks/accepts",
        _ABI5 + "the client's class copies the table of every dynamic base, the "
        "second one's too, and the library calls a slot that copy lacks",
        (
            FIXTURES["work"].header.replace(
                "virtual ~LyPart();", "virtual ~LyPart(); virtual int paint(int v);"
            ),
            FIXTURES["work"].source.replace(
                "{ return w->load(2)",
                "{ LyPart *p = w; return p->paint(0) + w->load(2)",
            )
            + "\nint LyPart::paint(int v) { return v; }",
        ),
        any_of=_SLOTS,
    ),
    _virtual(
        "second_base_virtual_inserted",
        "vfunc_inserted",
        "craft",
        "breaks/accepts",
        _ABI5 + "paint moves to the next slot of the second base's table, which "
        "the client's class has a copy of",
        (
            FIXTURES["craft"].header.replace(
                "virtual int paint", "virtual int ink(int v); virtual int paint"
            ),
            FIXTURES["craft"].source + "\nint LyPiece::ink(int v) { return 5 * v; }",
        ),
        any_of=_SLOTS,
    ),
    _virtual(
        "called_virtual_removed",
        "vfunc_removed",
        "device",
        "breaks/rejects",
        _ABI5 + "the next function moves into the slot; the source names the old one",
        (
            FIXTURES["device"].header.replace("virtual int read(int v); ", ""),
            FIXTURES["device"].source.split("\n", 1)[1],
        ),
        any_of="FUNC_VIRTUAL_REMOVED|TYPE_VTABLE_CHANGED",
    ),
    _virtual(
        "called_virtuals_reordered",
        "vfunc_reordered",
        "device",
        "breaks/accepts",
        _ABI5 + "slots follow declaration order, so two calls trade targets",
        swap(
            FIXTURES["device"],
            (
                "virtual int read(int v); virtual int write(int v);",
                "virtual int write(int v); virtual int read(int v);",
            ),
        ),
        any_of=_SLOTS,
    ),
    _virtual(
        "called_virtual_parameter_retyped",
        "vfunc_signature_changed",
        "device",
        "breaks/accepts",
        "The slot stays, but the argument is now taken from an SSE register",
        swap(
            FIXTURES["device"],
            ("virtual int read(int v)", "virtual int read(double v)"),
            ("LyDevice::read(int v)", "LyDevice::read(double v)"),
        ),
        any_of="FUNC_REMOVED|FUNC_PARAMS_CHANGED|TYPE_VTABLE_CHANGED",
    ),
    _virtual(
        "named_override_became_covariant",
        "vfunc_return_covariant",
        "clone",
        "keeps/accepts",
        _ABI5 + "LyItem is LyNamed's primary base, so the pointer needs no "
        "adjustment; a client that overrides clone with the old type no longer compiles",
        swap(
            FIXTURES["clone"],
            ("LyItem *clone() override", "LyNamed *clone() override"),
            ("LyItem *LyNamed::clone", "LyNamed *LyNamed::clone"),
        ),
        "FUNC_RETURN_COVARIANT_NARROWED",
        verdict_max="API_BREAK",
    ),
    _virtual(
        "derived_override_covariant_adjusted",
        "vfunc_return_covariant",
        "work",
        "breaks/accepts",
        _ABI5 + "the two return types differ by an offset, so the override gets a "
        "slot of its own, which the client's vtable does not have",
        swap(
            FIXTURES["work"],
            ("LyPart *make() override", "LyWork *make() override"),
            ("LyPart *LyWork::make", "LyWork *LyWork::make"),
        ),
        any_of=f"FUNC_RETURN_COVARIANT_NARROWED|{_SLOTS}",
    ),
    _virtual(
        "derived_virtual_became_noexcept",
        "vfunc_exception_spec_change",
        "service",
        "keeps/rejects",
        "[except.spec]/5: an override may not allow more exceptions",
        swap(
            FIXTURES["service"],
            ("open(int v);", "open(int v) noexcept;"),
            ("LyService::open(int v)", "LyService::open(int v) noexcept"),
        ),
        any_of="FUNC_NOEXCEPT_ADDED|FUNC_VIRTUAL_NOEXCEPT_ADDED",
    ),
    _virtual(
        "derived_virtual_became_pure",
        "vfunc_became_pure",
        "service",
        "breaks/rejects",
        "The client calls the base's version, which is no longer defined",
        _service(
            _DTOR,
            "virtual int open(int v) = 0;",
            _STATUS,
            _CLOSE,
            make="LyServiceImpl",
            open="struct LyServiceImpl : LyService "
            "{ int open(int v) override { return seed + v; } };",
        ),
        any_of="FUNC_VIRTUAL_BECAME_PURE|TYPE_BECAME_ABSTRACT",
    ),
    _virtual(
        "derived_virtual_lost_pure",
        "vfunc_lost_pure",
        "step",
        "keeps/accepts",
        _ABI5 + "the slot stays, and the client still overrides it",
        (
            FIXTURES["step"].header.replace(" = 0", ""),
            FIXTURES["step"].source + "\nint LyStep::next(int v) { return v; }",
        ),
        "TYPE_LOST_ABSTRACT",
    ),
    _virtual(
        "derived_pure_virtual_added",
        "pure_vfunc_added",
        "step",
        "breaks/rejects",
        "The library calls a slot the old vtable lacks; the new class is abstract",
        (
            FIXTURES["step"].header.replace(
                "= 0; }", "= 0; virtual int prev(int v) = 0; }"
            ),
            FIXTURES["step"].source.replace(
                "{ return s->", "{ return s->prev(0) * 0 + s->"
            ),
        ),
        any_of=f"FUNC_PURE_VIRTUAL_ADDED|{_SLOTS}",
    ),
    _virtual(
        "derived_method_became_virtual",
        "method_became_virtual",
        "service",
        "breaks/accepts",
        _ABI5 + "status takes a slot, and close moves behind it",
        swap(FIXTURES["service"], (_STATUS, f"virtual {_STATUS}")),
        any_of=f"FUNC_VIRTUAL_ADDED|VIRTUAL_METHOD_ADDED|{_SLOTS}",
    ),
    _virtual(
        "derived_method_became_nonvirtual",
        "method_became_nonvirtual",
        "service",
        "breaks/accepts",
        "The old client calls close through a slot the vtable no longer has",
        swap(FIXTURES["service"], (_CLOSE, "int close(int v);")),
        any_of=f"FUNC_VIRTUAL_REMOVED|{_SLOTS}",
    ),
    _virtual(
        "shape_override_added",
        "override_added",
        "circle",
        "keeps/accepts",
        "Same slot, and this override answers what the inherited function did",
        (
            FIXTURES["circle"].header.replace(
                "int radius;", "int area() override; int radius;"
            ),
            FIXTURES["circle"].source + "\nint LyCircle::area() { return 4; }",
        ),
        "FUNC_ADDED",
    ),
    _virtual(
        "disc_override_answers",
        "override_added",
        "disc",
        "keeps/differs",
        "Same slot; the old client calls LyRound::area by name, and a rebuilt "
        "one the override, which answers something else",
        (
            FIXTURES["disc"].header.replace(
                "int radius;", "int area() override; int radius;"
            ),
            FIXTURES["disc"].source + "\nint LyDisc::area() { return 9; }",
        ),
        "FUNC_ADDED",
    ),
    _virtual(
        "shape_override_removed",
        "override_removed",
        "square",
        "breaks/accepts",
        "The client's direct call names LySquare::area, which is no longer there",
        swap(
            FIXTURES["square"],
            (" int area() override;", ""),
            ("int LySquare::area() { return 4; }\n", ""),
        ),
        any_of="FUNC_REMOVED|FUNC_REMOVED_ELF_ONLY|FUNC_VIRTUAL_REMOVED",
    ),
    _virtual(
        "derived_virtual_became_final",
        "final_specifier_change",
        "filter",
        "keeps/rejects",
        "[class.virtual]/4: a final function cannot be overridden; its slot stays",
        swap(
            FIXTURES["filter"],
            ("virtual int accept(int v);", "virtual int accept(int v) final;"),
        ),
        "FUNC_BECAME_FINAL",
    ),
    _virtual(
        "derived_destructor_became_virtual",
        "virtual_dtor_added",
        "task",
        "breaks/accepts",
        _ABI5 + "a virtual destructor takes two slots, and run moves behind them",
        swap(FIXTURES["task"], ("public: ~LyTask", "public: virtual ~LyTask")),
        any_of=_SLOTS,
    ),
    _virtual(
        "derived_destructor_became_nonvirtual",
        "virtual_dtor_removed",
        "job",
        "breaks/accepts",
        _ABI5 + "the destructor's two slots go, and run moves to the front",
        swap(FIXTURES["job"], ("public: virtual ~LyJob", "public: ~LyJob")),
        any_of=_SLOTS,
    ),
    _virtual(
        "constructed_key_function_inlined",
        "key_function_change",
        "plugin",
        "breaks/accepts",
        "Itanium C++ ABI 5.2.3: without a key function the library no longer "
        "emits the vtable the client's inline constructor refers to",
        (
            FIXTURES["plugin"].header.replace(
                "start(int v);", "start(int v) { return 3 * v; }"
            ),
            FIXTURES["plugin"].source.split("\n", 1)[1],
        ),
        any_of="FUNC_BECAME_INLINE|FUNC_REMOVED|FUNC_REMOVED_ELF_ONLY",
    ),
    _virtual(
        "used_class_became_polymorphic",
        "became_polymorphic",
        "plain",
        "breaks/accepts",
        "Itanium C++ ABI 2.4: the vptr goes first and moves the member",
        swap(
            FIXTURES["plain"],
            ("int a; int get() const;", "int a; virtual int get() const;"),
        ),
        "VPTR_INTRODUCED",
    ),
    _virtual(
        "used_class_lost_polymorphism",
        "lost_polymorphism",
        "poly",
        "breaks/accepts",
        "Itanium C++ ABI 2.4: the vptr goes and the member moves to the front",
        swap(FIXTURES["poly"], ("virtual int get()", "int get()")),
        any_of="FUNC_VIRTUAL_REMOVED|TYPE_VTABLE_CHANGED",
    ),
    _virtual(
        "polymorphic_class_added_beside",
        "polymorphic_class_added",
        "plain",
        "keeps/accepts",
        "A new class adds exports; no old entity changes",
        (
            FIXTURES["plain"].header + "\nclass LyTimer "
            "{ public: virtual ~LyTimer(); virtual int tick(int v); };",
            FIXTURES["plain"].source
            + "\nLyTimer::~LyTimer() {}\nint LyTimer::tick(int v) { return v; }",
        ),
        "FUNC_ADDED",
    ),
    _virtual(
        "constructed_class_hidden",
        "vtable_symbol_visibility",
        "plugin",
        "breaks/rejects",
        "The library no longer exports the vtable and functions the client needs",
        # GNU visibility attributes are ignored by the PE linker. Give the
        # class internal linkage in the DLL and remove its public declaration.
        (
            "#ifndef _WIN32\n"
            + FIXTURES["plugin"].header.replace(
                "class LyPlugin {",
                'class __attribute__((visibility("hidden"))) LyPlugin {',
            )
            + "\n#endif",
            "#ifdef _WIN32\nnamespace {\n"
            + FIXTURES["plugin"].header
            + "\n#endif\n"
            + FIXTURES["plugin"].source
            + "\n#ifdef _WIN32\n}\n#endif",
        ),
        any_of="TYPE_VISIBILITY_CHANGED|FUNC_REMOVED|FUNC_VISIBILITY_CHANGED",
    ),
]

EDITS: tuple[ApiEdit, ...] = tuple(_EDITS)
