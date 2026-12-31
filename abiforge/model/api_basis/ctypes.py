"""The API basis: callbacks, unions, anonymous members, opaque types and typedefs.
The matching proofs are ``AbiLean.ApiBasis.CTypes``.

The client writes the callback and fills the ops table, so the library calls
code that was compiled for the old type. A client file hands its callback over
through ``_Generic``: passing a function pointer of an incompatible type is a
constraint violation in C (6.5.2.2, 6.5.16.1), but GCC before 14 only warns.
"""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Family, Fixture


def _typed(fn_type: str, name: str) -> str:
    """*name* as a ``fn_type``, ill-formed when the two types are incompatible."""
    return f"_Generic(&{name}, {fn_type}: &{name})"


def _callback(
    typedef: str, api: str, body: str, client_decl: str, client: str
) -> Fixture:
    return Fixture("callback", f"{typedef}\n{api};", client, body, client_decl)


_EACH_API = "int ct_each(const int *v, int n, ct_each_fn fn, void *user)"
_MAP_API = "int ct_map(const int *v, int n, ct_map_fn fn)"
_COPY_API = "int ct_copy(int total, ct_copy_fn fn)"
_LOG_API = "int ct_log(int code, ct_log_fn fn)"
_SCORE_API = "int ct_score(int n, ct_score_fn fn)"
_TRACE_API = "int ct_trace(float v, ct_trace_fn fn)"
_ORDER_API = "int ct_order(int a, int b, ct_order_fn fn)"
_ORDER_BODY = _ORDER_API + " { return fn(b, a) * 2; }"
_HOOK_BODY = "{ return fn(v) + 1; }"
_DRIVER_API = "int ct_probe(const struct ct_driver *drivers, int n)"
_PLUGIN_API = "int ct_load(const struct ct_plugin *p, int v)"


def _driver(slots: str = "") -> str:
    return (
        "struct ct_driver { int (*open)(int id); int (*close)(int id);"
        f"{slots} }};\n{_DRIVER_API};"
    )


def _codec(slots: str, name: str) -> str:
    return f"struct {name} {{ {slots} }};\nconst struct {name} *{name}_get(void);"


def _codec_body(name: str, *slots: tuple[str, str]) -> str:
    """Definitions of a library-owned table, one function per slot."""
    functions = [
        f"static int {name}_{slot}(int v) {{ return {expr}; }}" for slot, expr in slots
    ]
    entries = ", ".join(f"{name}_{slot}" for slot, _ in slots)
    return "\n".join(
        (
            *functions,
            f"static const struct {name} {name}_table = {{ {entries} }};",
            f"const struct {name} *{name}_get(void) {{ return &{name}_table; }}",
        )
    )


_ENCODE, _DECODE, _RESET = ("encode", "v + 1"), ("decode", "v * 3"), ("reset", "v + 40")
_ENC, _DEC, _RST = (
    "int (*encode)(int v);",
    "int (*decode)(int v);",
    "int (*reset)(int v);",
)

_CALLBACKS: dict[str, Fixture] = {
    "each": _callback(
        "typedef int (*ct_each_fn)(int value, void *user);",
        _EACH_API,
        _EACH_API + " { int s = 0, i; for (i = 0; i < n; i++) s += fn(v[i], user); "
        "return s; }",
        "static int ct_each_cb(int value, void *user) { return value * *(int *)user; }",
        "int v[2] = {3, 4}; int k = 2; "
        f"r += ct_each(v, 2, {_typed('ct_each_fn', 'ct_each_cb')}, &k);",
    ),
    "map": _callback(
        "typedef int (*ct_map_fn)(int index, int value);",
        _MAP_API,
        _MAP_API + " { int s = 0, i; for (i = 0; i < n; i++) s += fn(i, v[i]); "
        "return s; }",
        "static int ct_map_cb(int index, int value) { return index * 100 + value; }",
        f"int v[2] = {{3, 4}}; r += ct_map(v, 2, {_typed('ct_map_fn', 'ct_map_cb')});",
    ),
    "copy": _callback(
        "typedef int (*ct_copy_fn)(int done, int total);",
        _COPY_API,
        _COPY_API + " { return fn(total / 2, total); }",
        "static int ct_copy_cb(int done, int total) { return done * 100 + total; }",
        f"r += ct_copy(8, {_typed('ct_copy_fn', 'ct_copy_cb')});",
    ),
    "log": _callback(
        "typedef int (*ct_log_fn)(char *line);",
        _LOG_API,
        _LOG_API + " { char line[2]; line[0] = (char)('a' + code); line[1] = 0; "
        "return fn(line); }",
        "static int ct_log_cb(char *line) { return line[0]; }",
        f"r += ct_log(2, {_typed('ct_log_fn', 'ct_log_cb')});",
    ),
    "score": _callback(
        "typedef int (*ct_score_fn)(int v);",
        _SCORE_API,
        _SCORE_API + " { int s = 0, i; for (i = 1; i <= n; i++) s += fn(i); "
        "return s; }",
        "static int ct_score_cb(int v) { return v * v + 1000; }",
        f"r += ct_score(3, {_typed('ct_score_fn', 'ct_score_cb')});",
    ),
    "trace": _callback(
        "typedef int (*ct_trace_fn)(const char *name, float value);",
        _TRACE_API,
        _TRACE_API + ' { return fn("v", v); }',
        "static int ct_trace_cb(const char *name, float value) "
        "{ return name[0] + (int)(value * 4); }",
        f"r += ct_trace(1.5f, {_typed('ct_trace_fn', 'ct_trace_cb')});",
    ),
    "order": _callback(
        # Windows already defaults to ms_abi. The old callback must use
        # SysV on both hosts for this edit to change the argument registers.
        "#if defined(_WIN64) && defined(__x86_64__)\n"
        "#define CT_OLD_CALL __attribute__((sysv_abi))\n"
        "#else\n#define CT_OLD_CALL\n#endif\n"
        "typedef int (CT_OLD_CALL *ct_order_fn)(int a, int b);",
        _ORDER_API,
        _ORDER_BODY,
        "static CT_OLD_CALL int ct_order_cb(int a, int b) { return a * 100 + b; }",
        f"r += ct_order(3, 5, {_typed('ct_order_fn', 'ct_order_cb')});",
    ),
    "done": _callback(
        "typedef int (*ct_done_fn)(int status);",
        "int ct_finish(int v, ct_done_fn fn)",
        "int ct_finish(int v, ct_done_fn fn) { return fn(v) + 1; }",
        "static int ct_done_cb(int status) { return status * 2; }",
        f"r += ct_finish(4, {_typed('ct_done_fn', 'ct_done_cb')});",
    ),
    "hook": _callback(
        "typedef int (*ct_hook_fn)(int v);",
        "int ct_hook(int v, ct_hook_fn fn)",
        f"int ct_hook(int v, int (*fn)(int v)) {_HOOK_BODY}",
        "static int ct_hook_cb(int v) { return v * 3; }",
        "ct_hook_fn fn = ct_hook_cb; r += ct_hook(4, fn);",
    ),
    # The client owns an array of tables, so a slot also moves the next table.
    "driver": Fixture(
        "callback",
        _driver(),
        "static const struct ct_driver d[2] = "
        "{ {.open = ct_open_a, .close = ct_close_a}, "
        "{.open = ct_open_b, .close = ct_close_b} }; r += ct_probe(d, 2);",
        _DRIVER_API + " { int s = 0, i; for (i = 0; i < n; i++) "
        "s += drivers[i].open(i) + drivers[i].close(i); return s; }",
        "static int ct_open_a(int id) { return 1 + id; }\n"
        "static int ct_close_a(int id) { return 20 + id; }\n"
        "static int ct_open_b(int id) { return 300 + id; }\n"
        "static int ct_close_b(int id) { return 4000 + id; }",
    ),
    # The library owns these tables; the client only calls their slots.
    "codec": Fixture(
        "callback",
        _codec(f"{_ENC} {_DEC} {_RST}", "ct_codec"),
        "const struct ct_codec *c = ct_codec_get(); "
        "r += c->encode(2) + c->decode(5) + c->reset(1);",
        _codec_body("ct_codec", _ENCODE, _DECODE, _RESET),
    ),
    "plugin": Fixture(
        "callback",
        "struct ct_plugin { int version; int (*run)(int v); void *reserved0; };\n"
        f"{_PLUGIN_API};",
        "static const struct ct_plugin p = {.version = 1, .run = ct_plugin_run}; "
        "r += ct_load(&p, 5);",
        _PLUGIN_API + " { return p->version + p->run(v); }",
        "static int ct_plugin_run(int v) { return v * 7; }",
    ),
}


def _union(members: str, name: str, api: str) -> str:
    return f"union {name} {{ {members} }};\n{api};"


_VALUE_API = "int ct_value_int(const union ct_value *v)"
_SUM_API = "int ct_cell_sum(const union ct_cell *v, int n)"
_REAL_API = "int ct_real_twice(const union ct_real *v)"
_LANES_API = "int ct_wide_sum(const union ct_wide *v, int n)"
_PACK_API = "int ct_pack_sum(const union ct_pack *v, int n)"
_BUF_API = "int ct_buf_first(const union ct_buf *b)"
_SAMPLE_API = "int ct_measure(int channel, union ct_sample *out)"


def _sum(api: str) -> str:
    return f"{api} {{ int s = 0, i; for (i = 0; i < n; i++) s += v[i].i; return s; }}"


_UNIONS: dict[str, Fixture] = {
    "value": Fixture(
        "union",
        _union("int i; float f;", "ct_value", _VALUE_API),
        "union ct_value v; float f; v.f = 2.0f; f = v.f; v.i = 6; "
        "r += ct_value_int(&v) + (int)f;",
        _VALUE_API + " { return v->i + 1; }",
    ),
    # The library picks the alternative it answers with.
    "sample": Fixture(
        "union",
        _union("int milli; float value;", "ct_sample", _SAMPLE_API),
        "union ct_sample s; r += ct_measure(2, &s) + (int)(s.value * 2);",
        _SAMPLE_API + " { out->value = channel + 0.5f; return 1; }",
    ),
    "first": Fixture(
        "union",
        _union("int i; float f;", "ct_word", "int ct_word_int(const union ct_word *w)"),
        "union ct_word w = {7}; r += ct_word_int(&w);",
        "int ct_word_int(const union ct_word *w) { return w->i; }",
    ),
    "real": Fixture(
        "union",
        _union("int i; float f;", "ct_real", _REAL_API),
        "union ct_real v; v.f = 2; r += ct_real_twice(&v);",
        _REAL_API + " { return (int)(v->f * 2); }",
    ),
    "cell": Fixture(
        "union",
        _union("int i; char c[4];", "ct_cell", _SUM_API),
        "union ct_cell v[2]; v[0].i = 1; v[1].i = 20; r += ct_cell_sum(v, 2);",
        _sum(_SUM_API),
    ),
    "wide": Fixture(
        "union",
        _union("int i; double d;", "ct_wide", _LANES_API),
        "union ct_wide v[3]; v[0].d = 0; v[0].i = 1; v[1].d = 0; v[1].i = 20; "
        "v[2].d = 0; v[2].i = 300; r += ct_wide_sum(v, 3);",
        _sum(_LANES_API),
    ),
    "pack": Fixture(
        "union",
        _union("char c[5]; int i;", "ct_pack", _PACK_API),
        "union ct_pack v[2]; v[0].i = 1; v[1].i = 20; r += ct_pack_sum(v, 2);",
        _sum(_PACK_API),
    ),
    "bits": Fixture(
        "union",
        "int ct_mix(int v);\nunion ct_bits { int i; unsigned char byte[4]; };",
        "union ct_bits b; b.i = ct_mix(2); r += b.byte[0];",
        "int ct_mix(int v) { return v * 5; }",
    ),
    "buf": Fixture(
        "union",
        _union("int i; char c[8];", "ct_buf", _BUF_API),
        "union ct_buf b = {.c = {0}}; b.i = 9; r += ct_buf_first(&b);",
        _BUF_API + " { return b->i; }",
    ),
}

_EVENT_API = "int ct_event_key(const struct ct_event *e)"
_INPUT_API = "int ct_poll(int device, struct ct_input *out)"
_ITEM_API = "int ct_item_n(const struct ct_item *e)"
_MSG_API = "int ct_msg_tail(const struct ct_msg *m)"
_POINT_API = "int ct_point_sum(const struct ct_point *p)"

_ANONYMOUS: dict[str, Fixture] = {
    "event": Fixture(
        "anonymous_member",
        "struct ct_event { int type; union { int key; float pos; }; };\n"
        f"{_EVENT_API};",
        "struct ct_event e; float p; e.type = 1; e.pos = 2.0f; p = e.pos; e.key = 6; "
        "r += ct_event_key(&e) + (int)p;",
        _EVENT_API + " { return e->type * 100 + e->key; }",
    ),
    "input": Fixture(
        "anonymous_member",
        "struct ct_input { int type; union { int step; float ratio; }; };\n"
        f"{_INPUT_API};",
        "struct ct_input e; r += ct_poll(3, &e) + e.type * 10 + (int)(e.ratio * 4);",
        _INPUT_API + " { out->type = 1; out->ratio = device * 0.25f; return 1; }",
    ),
    "item": Fixture(
        "anonymous_member",
        f"struct ct_item {{ int id; union {{ int n; float w; }}; }};\n{_ITEM_API};",
        "struct ct_item e; e.id = 1; e.n = 6; r += ct_item_n(&e);",
        _ITEM_API + " { return e->id * 100 + e->n; }",
    ),
    "msg": Fixture(
        "anonymous_member",
        "struct ct_msg { int kind; union { int code; float level; }; int tail; };\n"
        f"{_MSG_API};",
        "struct ct_msg m; m.kind = 1; m.code = 6; m.tail = 50; r += ct_msg_tail(&m);",
        _MSG_API + " { return m->kind * 1000 + m->code * 100 + m->tail; }",
    ),
    "point": Fixture(
        "anonymous_member",
        f"struct ct_point {{ int x; int y; }};\n{_POINT_API};",
        "struct ct_point p = {3, 4}; p.x += 1; r += ct_point_sum(&p) * 10 + p.y;",
        _POINT_API + " { return p->x * 10 + p->y; }",
    ),
}

_TASK = "struct ct_task;\nstruct ct_task *ct_task_new(int v);\n"
_TASK_REST = "int ct_task_id(const struct ct_task *t);"
_CONN = "ct_conn *ct_connect(int port);\nint ct_conn_port(const ct_conn *c);"
_STREAM = "ct_stream ct_stream_open(int fd);\nint ct_stream_fd(ct_stream s);"

_OPAQUE: dict[str, Fixture] = {
    "task": Fixture(
        "forward_declaration",
        _TASK + _TASK_REST,
        "struct ct_task *t = ct_task_new(3); r += ct_task_id(t);",
        "struct ct_task { int id; };\nstatic struct ct_task ct_the_task;\n"
        "struct ct_task *ct_task_new(int v) { ct_the_task.id = v; "
        "return &ct_the_task; }\n"
        "int ct_task_id(const struct ct_task *t) { return t->id; }",
    ),
    "conn": Fixture(
        "forward_declaration",
        f"typedef struct ct_conn_st ct_conn;\n{_CONN}",
        "ct_conn *c = ct_connect(80); r += ct_conn_port(c);",
        "struct ct_conn_st { int port; };\nstatic struct ct_conn_st ct_the_conn;\n"
        "ct_conn *ct_connect(int port) { ct_the_conn.port = port; "
        "return &ct_the_conn; }\n"
        "int ct_conn_port(const ct_conn *c) { return c->port; }",
    ),
    "stream": Fixture(
        "forward_declaration",
        "struct ct_file;\nstruct ct_pipe;\ntypedef struct ct_file *ct_stream;\n"
        f"{_STREAM}",
        "ct_stream s = ct_stream_open(5); r += ct_stream_fd(s);",
        "struct ct_file { int fd; };\nstatic struct ct_file ct_the_file;\n"
        "ct_stream ct_stream_open(int fd) { ct_the_file.fd = fd; "
        "return &ct_the_file; }\n"
        "int ct_stream_fd(ct_stream s) { return s->fd; }",
    ),
}

_HALF_BODY = "ct_len ct_half(ct_len v) { return v / 2; }"

_TYPEDEFS: dict[str, Fixture] = {
    "len": Fixture(
        "typedef",
        "typedef int ct_len;\nct_len ct_half(ct_len v);",
        "ct_len n = -10; r += (int)ct_half(n);",
        _HALF_BODY,
    ),
    "out": Fixture(
        "typedef",
        "typedef int *ct_out;\nint ct_fetch(int key, ct_out out);",
        "int v[2] = {1, 7}; "
        "r += ct_fetch(3, _Generic(&v[0], ct_out: &v[0])) + v[0] * 10 + v[1];",
        "int ct_fetch(int key, ct_out out) { *out = key; return 1; }",
    ),
    "count": Fixture(
        "typedef",
        "typedef int ct_count;\nint ct_next(ct_count v);",
        "ct_count n = 4; r += ct_next(n);",
        "int ct_next(int v) { return v + 1; }",
    ),
}

FIXTURES: dict[str, Fixture] = {
    **_CALLBACKS,
    **_UNIONS,
    **_ANONYMOUS,
    **_OPAQUE,
    **_TYPEDEFS,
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
    any_of: str = "",
    verdict_max: str | None = None,
    needs: tuple[str, ...] = (),
) -> ApiEdit:
    return ApiEdit(
        name,
        (f"{FIXTURES[fixture].construct}/{cls}",),
        fixture,
        old,
        rebuilt,
        why,
        header=header,
        source=source,
        kinds=tuple(kinds.split()),
        any_of=(tuple(any_of.split()),) if any_of else (),
        verdict_max=verdict_max,
        needs=needs,
    )


def _header(fixture: str, old: str, new: str) -> str:
    text = FIXTURES[fixture].header
    if text.count(old) != 1:
        raise ValueError(f"{fixture}: {old!r} is not once in the header")
    return text.replace(old, new)


_CALLED = "The library calls the client's function with the new type's slots"
_REJECTED = "C has no conversion between the two function pointer types (6.5.16.1)"

_CALLBACK_EDITS = (
    _edit(
        "callback_index_param_inserted",
        "callback_param_added",
        "each",
        "breaks",
        "rejects",
        f"{_CALLED}: the old callback reads the index as its value. {_REJECTED}",
        _header("each", "(int value,", "(int index, int value,"),
        _EACH_API + " { int s = 0, i; for (i = 0; i < n; i++) "
        "s += fn(i, v[i], user); return s; }",
        "TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "callback_index_param_dropped",
        "callback_param_removed",
        "map",
        "breaks",
        "rejects",
        f"{_CALLED}: the old callback reads the value as its index. {_REJECTED}",
        _header("map", "int index, ", ""),
        _MAP_API + " { int s = 0, i; for (i = 0; i < n; i++) s += fn(v[i]); "
        "return s; }",
        "TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "callback_params_became_double",
        "callback_param_retyped",
        "copy",
        "breaks",
        "rejects",
        f"{_CALLED}: a double travels in xmm0, the old callback reads edi. {_REJECTED}",
        _header("copy", "(int done, int total)", "(double done, double total)"),
        _COPY_API + " { return fn(total / 2, total); }",
        "TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "callback_param_pointee_became_const",
        "callback_param_pointee_cv",
        "log",
        "keeps",
        "rejects",
        "The pointer arrives in the same register, whatever the pointee's "
        "const; int(char *) and int(const char *) are incompatible types",
        _header("log", "(char *line)", "(const char *line)"),
        kinds="TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "callback_result_became_double",
        "callback_return_changed",
        "score",
        "breaks",
        "rejects",
        "The library reads the result from xmm0, the old callback leaves it in "
        f"eax. {_REJECTED}",
        _header("score", "typedef int", "typedef double"),
        _SCORE_API + " { int s = 0, i; for (i = 1; i <= n; i++) s += (int)fn(i); "
        "return s; }",
        "TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "callback_became_variadic",
        "callback_variadic_change",
        "trace",
        "breaks",
        "rejects",
        "A variadic argument is promoted (6.5.2.2p7): the library passes a "
        f"double where the old callback reads a float. {_REJECTED}",
        _header("trace", "float value)", "...)"),
        kinds="TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "callback_became_ms_abi",
        "callback_convention_change",
        "order",
        "breaks",
        "rejects",
        "The library passes the arguments in ecx and edx, the old callback "
        "reads edi and esi; the convention is part of the function type",
        _header(
            "order",
            "int (CT_OLD_CALL *ct_order_fn)",
            "int (__attribute__((ms_abi)) *ct_order_fn)",
        ),
        any_of="TYPEDEF_BASE_CHANGED CALLING_CONVENTION_CHANGED",
        needs=("x86_64_calls",),
    ),
    _edit(
        "callback_typedef_added_beside",
        "callback_typedef_added",
        "done",
        "keeps",
        "accepts",
        "A typedef declares a name and no object or function",
        FIXTURES["done"].header + "\ntypedef void (*ct_abort_fn)(int status);",
        kinds="TYPEDEF_ADDED",
    ),
    _edit(
        "callback_typedef_dropped",
        "callback_typedef_removed",
        "hook",
        "keeps",
        "rejects",
        "The parameter keeps the type the typedef named; the client names the "
        "typedef itself",
        "int ct_hook(int v, int (*fn)(int v));",
        kinds="TYPEDEF_REMOVED",
    ),
    _edit(
        "ops_slot_added_at_end",
        "ops_slot_appended",
        "driver",
        "breaks",
        "accepts",
        "The library strides the client's array by the new size and reads a slot "
        "the old table lacks; a rebuilt designated initializer leaves it null",
        _driver(" int (*suspend)(int id);"),
        _DRIVER_API + " { int s = 0, i; for (i = 0; i < n; i++) { "
        "s += drivers[i].open(i) + drivers[i].close(i); "
        "if (drivers[i].suspend) s += drivers[i].suspend(i); } return s; }",
        any_of="TYPE_FIELD_ADDED TYPE_SIZE_CHANGED",
    ),
    _edit(
        "ops_slot_added_inside",
        "ops_slot_inserted",
        "codec",
        "breaks",
        "accepts",
        "The client baked the offsets of decode and reset: it calls the new slot "
        "for decode; names are resolved again on a rebuild",
        _codec(f"{_ENC} int (*level)(int v); {_DEC} {_RST}", "ct_codec"),
        _codec_body("ct_codec", _ENCODE, ("level", "v + 900"), _DECODE, _RESET),
        "TYPE_FIELD_OFFSET_CHANGED",
    ),
    _edit(
        "ops_slot_dropped",
        "ops_slot_removed",
        "codec",
        "breaks",
        "rejects",
        "The old call of decode lands in reset, and the name is gone",
        _codec(f"{_ENC} {_RST}", "ct_codec"),
        _codec_body("ct_codec", _ENCODE, _RESET),
        "TYPE_FIELD_REMOVED",
    ),
    _edit(
        "ops_slot_param_became_double",
        "ops_slot_signature_changed",
        "codec",
        "breaks",
        "accepts",
        "The old call passes edi, the slot reads xmm0; a rebuilt call converts "
        "its int argument",
        _codec(f"{_ENC} int (*decode)(double v); {_RST}", "ct_codec"),
        _codec_body("ct_codec", _ENCODE, _DECODE, _RESET).replace(
            "ct_codec_decode(int v)", "ct_codec_decode(double v)"
        ),
        "TYPE_FIELD_TYPE_CHANGED",
    ),
    _edit(
        "ops_reserved_became_slot",
        "ops_reserved_slot_used",
        "plugin",
        "keeps",
        "accepts",
        "The slot has the reserved pointer's size and offset, and an old table "
        "holds null there, which the library tests for",
        _header("plugin", "void *reserved0;", "int (*stop)(int v);"),
        _PLUGIN_API + " { return p->version + p->run(v) + "
        "(p->stop ? p->stop(v) : 0); }",
        kinds="USED_RESERVED_FIELD",
    ),
)

_BAKED = "The client's array has the old stride, the library reads the new one"

_STILL_ANSWERS = (
    "This library never touches the member, so the old client keeps the use it "
    "makes of it in its own object. The ceiling is for the other client, whose "
    "library still answers through the removed alternative (the edit beside this "
    "one): the headers and a stripped binary do not tell the two apart"
)

_UNION_EDITS = (
    _edit(
        "union_alternative_added",
        "union_member_added_absorbed",
        "value",
        "keeps",
        "accepts",
        "Every member sits at offset 0 and the new one is no larger or stricter",
        _header("value", "float f;", "float f; char c[4];"),
        kinds="UNION_FIELD_ADDED",
    ),
    _edit(
        "union_wide_alternative_added",
        "union_member_added_grows",
        "cell",
        "breaks",
        "accepts",
        f"{_BAKED}: 4 -> 8 bytes",
        _header("cell", "char c[4];", "char c[4]; double d;"),
        kinds="UNION_FIELD_ADDED TYPE_SIZE_CHANGED",
    ),
    _edit(
        "union_alternative_dropped",
        "union_member_removed_absorbed",
        "sample",
        "breaks",
        "rejects",
        "The library now answers through the member that is left, the old client "
        "reads those bytes as a float; the client names the member",
        _header("sample", " float value;", ""),
        _SAMPLE_API + " { out->milli = channel * 1000 + 500; return 1; }",
        kinds="UNION_FIELD_REMOVED",
    ),
    _edit(
        "union_unread_alternative_dropped",
        "union_member_removed_absorbed",
        "value",
        "keeps",
        "rejects",
        _STILL_ANSWERS,
        _header("value", " float f;", ""),
        kinds="UNION_FIELD_REMOVED",
        verdict_max="BREAKING",
    ),
    _edit(
        "union_wide_alternative_dropped",
        "union_member_removed_shrinks",
        "wide",
        "breaks",
        "rejects",
        f"{_BAKED}: 8 -> 4 bytes, and the client names the member",
        _header("wide", " double d;", ""),
        kinds="UNION_FIELD_REMOVED TYPE_SIZE_CHANGED",
    ),
    _edit(
        "union_alternative_float_to_unsigned",
        "union_member_retyped_same_size",
        "real",
        "breaks",
        "accepts",
        "The old client stores the bits of a float, the library reads an "
        "unsigned; a rebuilt store converts",
        _header("real", "float f;", "unsigned f;"),
        kinds="UNION_FIELD_TYPE_CHANGED",
    ),
    _edit(
        "union_alternative_widened",
        "union_member_resized",
        "cell",
        "breaks",
        "accepts",
        f"{_BAKED}: 4 -> 12 bytes",
        _header("cell", "char c[4];", "char c[12];"),
        kinds="UNION_FIELD_TYPE_CHANGED TYPE_SIZE_CHANGED",
    ),
    _edit(
        "union_alternative_renamed",
        "union_member_renamed",
        "value",
        "keeps",
        "rejects",
        "A member name is in no binary; the client names the old one",
        _header("value", "float f;", "float real;"),
        kinds="FIELD_RENAMED",
    ),
    _edit(
        "union_alternatives_swapped",
        "union_member_reordered",
        "first",
        "keeps",
        "differs",
        "Both members stay at offset 0; an initializer without a designator "
        "initializes the first named member (6.7.9p17), now the float",
        _header("first", "int i; float f;", "float f; int i;"),
        kinds="UNION_FIRST_MEMBER_CHANGED",
    ),
    _edit(
        "union_became_packed",
        "union_packing_change",
        "pack",
        "breaks",
        "accepts",
        f"{_BAKED}: 8 -> 5 bytes",
        _header("pack", "union ct_pack {", "union __attribute__((packed)) ct_pack {"),
        any_of="STRUCT_PACKING_CHANGED TYPE_SIZE_CHANGED",
        needs=("natural_layout",),
    ),
    _edit(
        "union_added_beside",
        "union_added",
        "value",
        "keeps",
        "accepts",
        "A type definition adds a name and no symbol",
        FIXTURES["value"].header + "\nunion ct_pair { short s[2]; int i; };",
        kinds="TYPE_ADDED",
    ),
    _edit(
        "union_dropped",
        "union_removed",
        "bits",
        "keeps",
        "rejects",
        "No symbol carries the type; the client names it",
        "int ct_mix(int v);",
        kinds="TYPE_REMOVED",
    ),
    _edit(
        "union_definition_withdrawn",
        "union_opaque",
        "buf",
        "keeps",
        "rejects",
        "The library's union is unchanged; a rebuilt client cannot allocate an "
        "incomplete type",
        f"union ct_buf;\n{_BUF_API};",
        f"union ct_buf {{ int i; char c[8]; }};\n{FIXTURES['buf'].source}",
        kinds="TYPE_BECAME_OPAQUE",
    ),
)

_ANONYMOUS_EDITS = (
    _edit(
        "anonymous_union_alternative_added",
        "anonymous_member_added",
        "event",
        "keeps",
        "accepts",
        "The new alternative shares the storage; no offset or size moves",
        _header("event", "float pos;", "float pos; char raw[4];"),
        any_of="UNION_FIELD_ADDED TYPE_FIELD_ADDED_COMPATIBLE",
    ),
    _edit(
        "anonymous_union_alternative_dropped",
        "anonymous_member_removed",
        "input",
        "breaks",
        "rejects",
        "The library now answers through the member that is left, the old client "
        "reads those bytes as a float; the client names the member",
        _header("input", " float ratio;", ""),
        _INPUT_API + " { out->type = 1; out->step = device; return 1; }",
        any_of="UNION_FIELD_REMOVED TYPE_FIELD_REMOVED",
    ),
    _edit(
        "anonymous_union_unread_alternative_dropped",
        "anonymous_member_removed",
        "event",
        "keeps",
        "rejects",
        _STILL_ANSWERS,
        _header("event", " float pos;", ""),
        any_of="UNION_FIELD_REMOVED TYPE_FIELD_REMOVED",
        verdict_max="BREAKING",
    ),
    _edit(
        "point_fields_overlaid_with_array",
        "fields_grouped_in_anonymous",
        "point",
        "keeps",
        "accepts",
        "An anonymous member's names belong to the enclosing struct "
        "(6.7.2.1p13) and x and y keep offsets 0 and 4; braces elide",
        _header(
            "point", "int x; int y;", "union { struct { int x; int y; }; int v[2]; };"
        ),
    ),
    _edit(
        "anonymous_union_named",
        "anonymous_became_named",
        "item",
        "keeps",
        "rejects",
        "The members keep their offsets and are now reached through u",
        _header("item", "float w; };", "float w; } u;"),
        _ITEM_API + " { return e->id * 100 + e->u.n; }",
        kinds="FIELD_RENAMED",
    ),
    _edit(
        "anonymous_union_widened",
        "anonymous_union_grew",
        "msg",
        "breaks",
        "accepts",
        "The double raises the union's alignment to 8: code moves from 4 to 8 "
        "and tail from 8 to 16",
        _header("msg", "float level;", "float level; double exact;"),
        kinds="TYPE_FIELD_OFFSET_CHANGED TYPE_SIZE_CHANGED",
    ),
)

_OPAQUE_EDITS = (
    _edit(
        "incomplete_struct_added",
        "forward_added",
        "task",
        "keeps",
        "accepts",
        "An incomplete type has no layout and no symbol",
        _TASK + "struct ct_pool;\n" + _TASK_REST,
    ),
    _edit(
        "opaque_tag_renamed",
        "tag_renamed",
        "conn",
        "keeps",
        "accepts",
        "Clients hold a pointer to the type and name it by the typedef; C puts "
        "no tag in a symbol. A header that declares struct ct_conn_st itself, to "
        "avoid the include, conflicts with the new typedef",
        _header("conn", "struct ct_conn_st", "struct ct_connection"),
        FIXTURES["conn"].source.replace("ct_conn_st", "ct_connection"),
        any_of="TYPEDEF_BASE_CHANGED TYPE_REMOVED",
        verdict_max="API_BREAK",
    ),
    _edit(
        "handle_names_other_struct",
        "handle_retargeted",
        "stream",
        "keeps",
        "accepts",
        "The handle is a pointer to an incomplete type before and after, and "
        "the library alone reads what it points at. A client that keeps the "
        "handle in a struct ct_file * no longer compiles",
        _header("stream", "typedef struct ct_file", "typedef struct ct_pipe"),
        FIXTURES["stream"].source.replace("ct_file", "ct_pipe"),
        kinds="TYPEDEF_BASE_CHANGED",
        verdict_max="API_BREAK",
    ),
)

_TYPEDEF_EDITS = (
    _edit(
        "typedef_len_widened",
        "retarget_size_change",
        "len",
        "breaks",
        "accepts",
        "The old client passes 32 bits of a register the library reads as 64",
        _header("len", "typedef int", "typedef long"),
        kinds="TYPEDEF_BASE_CHANGED",
        needs=("wide_long",),
    ),
    _edit(
        "typedef_out_pointee_widened",
        "retarget_pointee",
        "out",
        "breaks",
        "rejects",
        "The library stores 8 bytes through the pointer the client gave to a "
        "4-byte int; int * does not convert to long * (6.5.16.1)",
        _header("out", "typedef int", "typedef long"),
        kinds="TYPEDEF_BASE_CHANGED",
    ),
    _edit(
        "typedef_count_dropped",
        "typedef_removed",
        "count",
        "keeps",
        "rejects",
        "The function keeps the type the typedef named; the client names the typedef",
        "int ct_next(int v);",
        kinds="TYPEDEF_REMOVED",
    ),
    _edit(
        "typedef_count_renamed",
        "typedef_renamed",
        "count",
        "keeps",
        "rejects",
        "The type behind the new name is the same; the old name is gone",
        "typedef int ct_number;\nint ct_next(ct_number v);",
        kinds="TYPEDEF_REMOVED",
    ),
)

EDITS: tuple[ApiEdit, ...] = (
    *_CALLBACK_EDITS,
    *_UNION_EDITS,
    *_ANONYMOUS_EDITS,
    *_OPAQUE_EDITS,
    *_TYPEDEF_EDITS,
)

_WAIT = "int ct_wait(int v, CtWaitFn fn)"
_ATEXIT = "int ct_at_exit(int v, CtExitFn fn)"

CXX_FIXTURES: dict[str, Fixture] = {
    # Since C++17 noexcept is part of the function type, and of the mangled name.
    "wait": Fixture(
        "callback",
        f"using CtWaitFn = int (*)(int);\n{_WAIT};",
        "r += ct_wait(4, ct_wait_cb);",
        f"{_WAIT} {{ return fn(v) + 1; }}",
        "static int ct_wait_cb(int v) { return v * 2; }",
        since=201703,
    ),
    "exit": Fixture(
        "callback",
        f'using CtExitFn = int (*)(int);\nextern "C" {_ATEXIT};',
        "r += ct_at_exit(4, ct_exit_cb);",
        f"{_ATEXIT} {{ return fn(v) + 3; }}",
        "static int ct_exit_cb(int v) { return v * 2; }",
        since=201703,
    ),
    "logger": Fixture(
        "forward_declaration",
        "class CtLogger;\nint ct_level();",
        "CtLogger *l = nullptr; r += ct_level() + (l == nullptr);",
        "int ct_level() { return 3; }",
    ),
    "slot": Fixture(
        "typedef",
        "typedef int CtSlot;\nint ct_slot_at(CtSlot slot);",
        "CtSlot s = 4; r += ct_slot_at(s);",
        "int ct_slot_at(CtSlot slot) { return static_cast<int>(slot) + 10; }",
    ),
}

CXX_EDITS: tuple[ApiEdit, ...] = (
    ApiEdit(
        "callback_became_noexcept",
        ("callback/callback_noexcept_change",),
        "wait",
        "breaks",
        "rejects",
        "The mangled parameter becomes PDoFiiE, and a function that may throw "
        "does not convert to a noexcept function pointer",
        header=f"using CtWaitFn = int (*)(int) noexcept;\n{_WAIT};",
        kinds=("TYPEDEF_BASE_CHANGED",),
        any_of=(("FUNC_PARAMS_CHANGED", "FUNC_REMOVED"),),
    ),
    ApiEdit(
        "c_callback_became_noexcept",
        ("callback/callback_noexcept_change",),
        "exit",
        "keeps",
        "rejects",
        "A C linkage name holds no types and the call is the same; a function "
        "that may throw does not convert to a noexcept function pointer",
        header=f'using CtExitFn = int (*)(int) noexcept;\nextern "C" {_ATEXIT};',
        kinds=("TYPEDEF_BASE_CHANGED",),
    ),
    ApiEdit(
        "incomplete_class_dropped",
        ("forward_declaration/forward_removed",),
        "logger",
        "keeps",
        "rejects",
        "An incomplete type has no layout and no symbol; the client names it",
        header="int ct_level();",
    ),
    ApiEdit(
        "typedef_slot_became_unsigned",
        ("typedef/retarget_same_size",),
        "slot",
        "breaks",
        "accepts",
        "The mangled name holds the type behind the typedef: ct_slot_at(int) is "
        "gone, and a rebuilt call links to ct_slot_at(unsigned)",
        header="typedef unsigned CtSlot;\nint ct_slot_at(CtSlot slot);",
        kinds=("TYPEDEF_BASE_CHANGED",),
        any_of=(("FUNC_PARAMS_CHANGED", "FUNC_REMOVED"),),
    ),
)

FAMILIES: tuple[Family, ...] = (
    Family("c_ctypes", "ct", "c", FIXTURES, EDITS),
    Family("cxx_ctypes", "cu", "c++", CXX_FIXTURES, CXX_EDITS),
)
