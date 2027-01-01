"""Constants a client compiles in, objects it reads, and header-only bodies.

A macro or an inline body is copied into the client when it is compiled; an
exported object is read when the client runs. Every edit here is decided by
which of the two its use is. The matching proofs are
``AbiLean.ApiBasis.Constants``.
"""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Family, Fixture

_BAKED = "The client's preprocessor replaced the macro: its value is in the old binary"

# --- C: macros ----------------------------------------------------------------

_MACRO = "header_constant"

C_FIXTURES: dict[str, Fixture] = {
    # A capacity the client sizes its own buffer with.
    "capacity": Fixture(
        _MACRO,
        "#define CN_MAX_ITEMS 16\nint cn_fill(int *out, int n);",
        "int a[CN_MAX_ITEMS]; r += cn_fill(a, CN_MAX_ITEMS); r += a[3];",
        "int cn_fill(int *out, int n) { int i; "
        "for (i = 0; i < n; i++) out[i] = i; return n; }",
    ),
    "flag": Fixture(
        _MACRO,
        "#define CN_FLAG_SHIFT 4\n#define CN_FLAG_SYNC (1u << CN_FLAG_SHIFT)\n"
        "int cn_mode(unsigned flags);",
        "r += cn_mode(CN_FLAG_SYNC);",
        "int cn_mode(unsigned flags) { return (int)flags + 1; }",
    ),
    "host": Fixture(
        _MACRO,
        '#define CN_DEFAULT_HOST "localhost"\nint cn_resolve(const char *host);',
        "r += cn_resolve(CN_DEFAULT_HOST);",
        "int cn_resolve(const char *host) { int n = 0; "
        "while (*host) n = n * 3 + *host++; return n & 0xffff; }",
    ),
    "ratio": Fixture(
        _MACRO,
        "#define CN_RATIO 1.5\nint cn_grow(double by);",
        "r += cn_grow(CN_RATIO);",
        "int cn_grow(double by) { return (int)(by * 100); }",
    ),
    # A bound a client compares a signed number with.
    "threshold": Fixture(
        _MACRO,
        "#define CN_THRESHOLD 100\nint cn_level(void);",
        "r += cn_level() < CN_THRESHOLD ? 1 : 2;",
        "int cn_level(void) { return -1; }",
    ),
    "scale": Fixture(
        _MACRO,
        "#define CN_SCALE(v) ((v) * 2)",
        "r += CN_SCALE(r + 3);",
    ),
    "square": Fixture(
        _MACRO,
        "#define cn_square(v) ((v) * (v))",
        "r += cn_square(5);",
    ),
    "open": Fixture(
        _MACRO,
        "int cn_open_mode(int id, int mode);\n#define cn_open(id) cn_open_mode((id), 1)",
        "r += cn_open(7);",
        "int cn_open_mode(int id, int mode) { return id * 10 + mode; }",
    ),
    "release": Fixture(
        _MACRO,
        "#define CN_VERSION_MAJOR 2\n#define CN_VERSION_MINOR 4\n"
        "#define CN_VERSION_PATCH 0\nint cn_minor(void);",
        "r += cn_minor() >= CN_VERSION_MINOR;",
        "int cn_minor(void) { return 9; }",
    ),
    # The library reads what the client passes: a version of a format, which is
    # named as the number of a release is.
    "format": Fixture(
        _MACRO,
        "#define CN_CONFIG_VERSION 1\nint cn_load(int version);",
        "r += cn_load(CN_CONFIG_VERSION);",
        "int cn_load(int version) { return version * 10; }",
    ),
    "span": Fixture(
        _MACRO,
        "#define CN_SPAN (8 + 4)",
        "r += CN_SPAN * 2;",
    ),
    "stride": Fixture(
        _MACRO,
        "#define _CN_STEP 4\n#define CN_STRIDE (_CN_STEP * 2)",
        "r += CN_STRIDE;",
    ),
    "ready": Fixture(
        "variable", "extern int cn_ready;", "r += cn_ready;", "int cn_ready = 4;"
    ),
    # Two names of one object, as `environ` and `__environ` are.
    "level": Fixture(
        "variable",
        "extern int cn_level_now;\nextern int cn_level_default;\nint cn_reported(void);",
        "cn_level_now = 5; r += cn_reported();",
        "int cn_level_default = 3;\n"
        # Darwin Clang does not support the GNU alias attribute. Its assembler
        # can give the same section address two exported C names.
        "#if defined(__APPLE__) && defined(__MACH__)\n"
        '__asm__(".globl _cn_level_now\\n.set _cn_level_now, _cn_level_default");\n'
        "#else\n"
        'extern int cn_level_now __attribute__((weak, alias("cn_level_default")));\n'
        "#endif\n"
        "int cn_reported(void) { return cn_level_default; }",
    ),
    # A library may use an instruction that faults on a less aligned address.
    "lane": Fixture(
        "variable",
        "extern int cn_lane[4] __attribute__((aligned(16)));\nint cn_lane_fits(void);",
        "r += cn_lane[0] + cn_lane_fits();",
        "int cn_lane[4] __attribute__((aligned(16))) = {1, 2, 3, 4};\n"
        "int cn_lane_fits(void) { volatile unsigned long at = (unsigned long)cn_lane; "
        "return at % __alignof__(cn_lane) == 0; }",
    ),
    "connect": Fixture(
        _MACRO,
        "int cn_connect(int port);",
        "r += cn_connect(80);",
        "int cn_connect(int port) { return port; }",
    ),
}


def _macro(
    name: str,
    cls: str,
    fixture: str,
    rebuilt: str,
    why: str,
    old: str,
    new: str,
    kinds: str = "",
    source: str | None = None,
    verdict_max: str | None = None,
) -> ApiEdit:
    """One macro edit: *old* becomes *new* in the fixture's header.

    No macro is a symbol, so an old client keeps running through all of them.
    """
    header = C_FIXTURES[fixture].header
    if header.count(old) != 1:
        raise ValueError(f"{name}: {old!r} is not in the fixture once")
    return ApiEdit(
        name,
        (f"{_MACRO}/{cls}",),
        fixture,
        "keeps",
        rebuilt,
        why,
        header=header.replace(old, new),
        source=source,
        kinds=tuple(kinds.split()),
        verdict_max=verdict_max,
    )


_ITEMS = "#define CN_MAX_ITEMS 16"
_SCALE = "#define CN_SCALE(v) ((v) * 2)"
_GONE = "The name means nothing to a client compiled against the new header"

C_EDITS: tuple[ApiEdit, ...] = (
    _macro(
        "macro_capacity_raised",
        "macro_value_changed",
        "capacity",
        "differs",
        _BAKED,
        _ITEMS,
        "#define CN_MAX_ITEMS 32",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "macro_flag_moved",
        "macro_value_changed",
        "flag",
        "differs",
        f"{_BAKED}; CN_FLAG_SYNC changes through the macro it names",
        "#define CN_FLAG_SHIFT 4",
        "#define CN_FLAG_SHIFT 5",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "macro_release_bumped",
        "macro_value_changed",
        "release",
        "accepts",
        "The number of the release the client was compiled against, one of the "
        "three its header states. A comparison with it is meant to hold for every "
        "later release",
        "#define CN_VERSION_MINOR 4",
        "#define CN_VERSION_MINOR 5",
        "PUBLIC_MACRO_VERSION_CHANGED",
    ),
    _macro(
        "macro_format_version_raised",
        "macro_value_changed",
        "format",
        "differs",
        f"{_BAKED}. The header states no release, so the name does not make this "
        "number one: the client passes it to the library",
        "#define CN_CONFIG_VERSION 1",
        "#define CN_CONFIG_VERSION 2",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "macro_changed_through_reserved",
        "macro_value_changed",
        "stride",
        "differs",
        f"{_BAKED}; CN_STRIDE changes through a macro no client names",
        "#define _CN_STEP 4",
        "#define _CN_STEP 5",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "macro_string_changed",
        "macro_value_changed",
        "host",
        "differs",
        _BAKED,
        '"localhost"',
        '"127.0.0.1"',
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "macro_ratio_changed",
        "macro_value_changed",
        "ratio",
        "differs",
        _BAKED,
        "1.5",
        "1.25",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "macro_added_beside",
        "macro_added",
        "capacity",
        "accepts",
        "No old source can name the new macro",
        _ITEMS,
        _ITEMS + "\n#define CN_MIN_ITEMS 2",
        "PUBLIC_MACRO_ADDED",
    ),
    _macro(
        "macro_dropped",
        "macro_removed",
        "capacity",
        "rejects",
        f"{_BAKED}. {_GONE}",
        _ITEMS,
        "",
        "PUBLIC_MACRO_REMOVED",
    ),
    _macro(
        "macro_string_dropped",
        "macro_removed",
        "host",
        "rejects",
        f"{_BAKED}. {_GONE}",
        '#define CN_DEFAULT_HOST "localhost"',
        "",
        "PUBLIC_MACRO_REMOVED",
    ),
    _macro(
        "macro_became_unsigned",
        "macro_type_changed",
        "threshold",
        "differs",
        "C11 6.3.1.8: -1 < 100u compares as unsigned, so the test turns false",
        "100",
        "100u",
        "PUBLIC_MACRO_EXPANSION_CHANGED",
    ),
    _macro(
        "macro_written_as_expression",
        "macro_respelled",
        "capacity",
        "accepts",
        "In parentheses 4 * 4 has the value and the type of 16 wherever a client "
        "writes an expression, #if included",
        "16",
        "(4 * 4)",
    ),
    _macro(
        "macro_lost_parentheses",
        "macro_respelled",
        "span",
        "differs",
        "C11 6.10.3p9 replaces tokens, not values: CN_SPAN * 2 becomes "
        "8 + 4 * 2, which is 16 and not 24",
        "(8 + 4)",
        "8 + 4",
        "PUBLIC_MACRO_EXPANSION_CHANGED",
    ),
    _macro(
        "macro_became_enumerator",
        "macro_became_constant",
        "capacity",
        "accepts",
        "An enumerator is an int constant expression of the same value. A client "
        "that tests #ifdef CN_MAX_ITEMS now takes the other branch, hence the "
        "risk ceiling",
        _ITEMS,
        "enum { CN_MAX_ITEMS = 16 };",
        "PUBLIC_CONSTANT_FORM_CHANGED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _macro(
        "function_macro_added_beside",
        "function_macro_added",
        "scale",
        "accepts",
        "No old source can name the new macro",
        _SCALE,
        _SCALE + "\n#define CN_HALVE(v) ((v) / 2)",
        "PUBLIC_MACRO_ADDED",
    ),
    _macro(
        "function_macro_dropped",
        "function_macro_removed",
        "scale",
        "rejects",
        f"The client carries the expansion. {_GONE}",
        _SCALE,
        "",
        "PUBLIC_MACRO_REMOVED",
    ),
    _macro(
        "function_macro_factor_changed",
        "function_macro_body_changed",
        "scale",
        "differs",
        "The client carries the old expansion; a rebuilt one gets the new",
        "((v) * 2)",
        "((v) * 3)",
        "PUBLIC_MACRO_EXPANSION_CHANGED",
    ),
    _macro(
        "function_macro_argument_changed",
        "function_macro_body_changed",
        "open",
        "differs",
        "The argument the macro supplies is compiled into the client",
        "cn_open_mode((id), 1)",
        "cn_open_mode((id), 2)",
        "PUBLIC_MACRO_EXPANSION_CHANGED",
    ),
    _macro(
        "function_macro_param_added",
        "function_macro_params_changed",
        "scale",
        "rejects",
        "C11 6.10.3p4: an invocation has as many arguments as the macro parameters",
        "CN_SCALE(v) ((v) * 2)",
        "CN_SCALE(v, by) ((v) * (by))",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "macro_became_function_like",
        "macro_form_changed",
        "capacity",
        "rejects",
        "C11 6.10.3p10: a function-like macro's name without ( is not replaced, "
        "and it names nothing else",
        _ITEMS,
        "#define CN_MAX_ITEMS(kind) ((kind) ? 32 : 16)",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "function_macro_became_object_like",
        "macro_form_changed",
        "scale",
        "rejects",
        "The argument list stays behind the expansion: 2 is no function",
        "CN_SCALE(v) ((v) * 2)",
        "CN_SCALE 2",
        "PUBLIC_MACRO_VALUE_CHANGED",
    ),
    _macro(
        "function_macro_became_function",
        "macro_became_function",
        "square",
        "accepts",
        "The call is written the same. A client that passes a double, or needs a "
        "constant expression, had one and has none now, hence the risk ceiling",
        "#define cn_square(v) ((v) * (v))",
        "int cn_square(int v);",
        "FUNC_ADDED PUBLIC_MACRO_EXPANSION_CHANGED",
        source="int cn_square(int v) { return v * v; }",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _macro(
        "macro_redirects_function",
        "macro_hides_declaration",
        "connect",
        "differs",
        "The old client calls the function, still exported; the new macro sends a "
        "rebuilt call to another one",
        "int cn_connect(int port);",
        "int cn_connect(int port);\nint cn_connect_tls(int port, int tls);\n"
        "#define cn_connect(port) cn_connect_tls((port), 1)",
        "FUNC_ADDED PUBLIC_MACRO_EXPANSION_CHANGED",
        source="int (cn_connect)(int port) { return port; }\n"
        "int cn_connect_tls(int port, int tls) { return port + 1000 * tls; }",
    ),
    ApiEdit(
        "object_renamed_plain",
        ("variable/variable_renamed",),
        "ready",
        "breaks",
        "rejects",
        "The old client imports cn_ready, which the library no longer defines",
        header="extern int cn_is_ready;",
        source="int cn_is_ready = 4;",
        kinds=("VAR_REMOVED",),
    ),
    ApiEdit(
        "object_alignment_raised",
        ("variable/alignment_change",),
        "lane",
        "breaks",
        "accepts",
        "A client that holds the copy of cn_lane placed it for 16 bytes, and the "
        "library now relies on 64",
        header=C_FIXTURES["lane"].header.replace("aligned(16)", "aligned(64)"),
        source=C_FIXTURES["lane"].source.replace("aligned(16)", "aligned(64)"),
        kinds=("VAR_ALIGNMENT_CHANGED",),
    ),
    ApiEdit(
        "object_alias_separated",
        ("variable/shared_storage_change",),
        "level",
        "breaks",
        "differs",
        "What the client stores under one name the library no longer reads under "
        "the other",
        source="int cn_level_default = 3;\nint cn_level_now = 3;\n"
        "int cn_reported(void) { return cn_level_default; }",
        kinds=("EXPORTED_OBJECT_ALIAS_CHANGED",),
    ),
)

# --- C++: static data members, inline functions --------------------------------

_STATIC = "static_member"
_INLINE = "inline_function"
_OBJECT = "An exported object is read when the client runs"

CXX_FIXTURES: dict[str, Fixture] = {
    "total": Fixture(
        _STATIC,
        "class CsTotal { public: static int total; static int bump(); };",
        "CsTotal::total = 5; r += CsTotal::bump() + CsTotal::total;",
        "int CsTotal::total = 3;\nint CsTotal::bump() { return total += 1; }",
    ),
    "bound": Fixture(
        _STATIC,
        "struct CsBound { static const int kMax = 8; static int fill(int *out, int n); };",
        "int a[CsBound::kMax]; r += CsBound::fill(a, CsBound::kMax);",
        "int CsBound::fill(int *out, int n) "
        "{ for (int i = 0; i < n; ++i) out[i] = i; return n; }",
    ),
    "depth": Fixture(
        _STATIC,
        "struct CsDepth { static constexpr int kDepth = 4; static int depth(); };",
        "enum { n = CsDepth::kDepth * 2 }; r += n + CsDepth::depth();",
        "int CsDepth::depth() { return 4; }",
    ),
    "twice": Fixture(
        _INLINE,
        "inline int cs_twice(int v) { int out = v * 2; return out; }",
        "r += cs_twice(6);",
    ),
    "price": Fixture(
        _INLINE,
        "int cs_net(int v);\ninline int cs_price(int v) { return cs_net(v) + 1; }",
        "r += cs_price(6);",
        "int cs_net(int v) { return v * 3; }",
    ),
    "cells": Fixture(
        _INLINE,
        "inline int cs_cells(int w, int h) { return w * h; }",
        "r += cs_cells(6, 7);",
    ),
}


def _cxx(
    name: str,
    cls: str,
    fixture: str,
    old: str,
    rebuilt: str,
    why: str,
    header: str,
    kinds: str = "",
    source: str | None = None,
    verdict_max: str | None = None,
) -> ApiEdit:
    construct = CXX_FIXTURES[fixture].construct
    return ApiEdit(
        name,
        (f"{construct}/{cls}",),
        fixture,
        old,
        rebuilt,
        why,
        header=header,
        source=source,
        kinds=tuple(kinds.split()),
        verdict_max=verdict_max,
    )


CXX_EDITS: tuple[ApiEdit, ...] = (
    _cxx(
        "static_member_added_beside",
        "static_member_added",
        "total",
        "keeps",
        "accepts",
        "A static member is an object of its own: no old symbol or layout moves",
        "class CsTotal { public: static int total; static int bump(); "
        "static int peak; };",
        "VAR_ADDED",
        CXX_FIXTURES["total"].source + "\nint CsTotal::peak = 9;",
    ),
    _cxx(
        "static_constant_added_beside",
        "static_member_added",
        "bound",
        "keeps",
        "accepts",
        "An in-class constant adds no symbol, and no old source names it",
        "struct CsBound { static const int kMax = 8; static const int kMin = 1; "
        "static int fill(int *out, int n); };",
    ),
    _cxx(
        "static_member_dropped",
        "static_member_removed",
        "total",
        "breaks",
        "rejects",
        "The object an old client binds to is gone, and so is the name",
        "class CsTotal { public: static int bump(); };",
        "VAR_REMOVED",
        "static int total = 3;\nint CsTotal::bump() { return total += 1; }",
    ),
    _cxx(
        "static_constant_dropped",
        "static_member_removed",
        "bound",
        "keeps",
        "rejects",
        "The old client has the value 8, not a symbol; the name is gone",
        "struct CsBound { static int fill(int *out, int n); };",
        "CONSTANT_REMOVED",
    ),
    _cxx(
        "static_member_became_double",
        "static_member_retyped",
        "total",
        "breaks",
        "accepts",
        "The mangled name has no type: the old client reads four bytes of a double",
        "class CsTotal { public: static double total; static int bump(); };",
        "VAR_TYPE_CHANGED",
        "double CsTotal::total = 3;\nint CsTotal::bump() { return (int)(total += 1); }",
    ),
    _cxx(
        "static_constant_raised",
        "static_member_value_changed",
        "bound",
        "keeps",
        "differs",
        "[class.static.data]: the in-class initializer is a constant expression, "
        "so 8 is compiled into the old client",
        "struct CsBound { static const int kMax = 9; static int fill(int *out, int n); };",
        "CONSTANT_CHANGED",
    ),
    _cxx(
        "static_constant_became_constexpr",
        "static_member_became_constexpr",
        "bound",
        "keeps",
        "accepts",
        "Both are constant expressions of the same value and type",
        "struct CsBound { static constexpr int kMax = 8; "
        "static int fill(int *out, int n); };",
    ),
    _cxx(
        "static_constant_left_header",
        "static_member_lost_constexpr",
        "depth",
        "keeps",
        "rejects",
        "The value left the header: kDepth is no constant expression any more",
        "struct CsDepth { static const int kDepth; static int depth(); };",
        "CONSTANT_REMOVED",
        "const int CsDepth::kDepth = 4;\nint CsDepth::depth() { return 4; }",
    ),
    _cxx(
        "static_member_became_const",
        "static_member_cv_change",
        "total",
        "breaks",
        "rejects",
        "The library reads the constant it was compiled with, not what an old "
        "client stores; a rebuilt one may not assign",
        "class CsTotal { public: static const int total; static int bump(); };",
        "VAR_BECAME_CONST",
        "const int CsTotal::total = 3;\nint CsTotal::bump() { return total + 1; }",
    ),
    _cxx(
        "static_member_made_private",
        "static_member_access_narrowed",
        "total",
        "keeps",
        "rejects",
        "Access is checked at compile time and is in no symbol",
        "class CsTotal { static int total; public: static int bump(); };",
        "VAR_ACCESS_CHANGED",
    ),
    _cxx(
        "inline_param_added",
        "inline_signature_changed",
        "twice",
        "keeps",
        "rejects",
        "The client compiled its own copy; the new declaration needs a second "
        "argument. In C++ the parameters name the overload: the old one is gone",
        "inline int cs_twice(int v, int by) { int out = v * by; return out; }",
        "INLINE_FUNCTION_REMOVED",
    ),
    _cxx(
        "inline_body_rescaled",
        "inline_body_changed",
        "twice",
        "keeps",
        "differs",
        "[basic.def.odr]: the client compiled its own copy of the old body",
        "inline int cs_twice(int v) { int out = v * 4; return out; }",
        "INLINE_BODY_CHANGED",
    ),
    _cxx(
        "inline_local_renamed",
        "inline_body_refactored",
        "twice",
        "keeps",
        "accepts",
        "A local variable's name is in no value, symbol or call",
        "inline int cs_twice(int v) { int doubled = v * 2; return doubled; }",
    ),
    _cxx(
        "inline_started_new_call",
        "inline_calls_new_export",
        "price",
        "keeps",
        "accepts",
        "The old client carries the old body and its export stays. A rebuilt one "
        "imports cs_net_rounded, so it cannot start on the previous release of the "
        "library, hence the risk ceiling",
        "int cs_net(int v);\nint cs_net_rounded(int v, int to);\n"
        "inline int cs_price(int v) { return cs_net_rounded(v, 1) + 1; }",
        "FUNC_ADDED PUBLIC_CONSUMER_COMPILED_DEPENDENCY_CHANGED",
        "int cs_net(int v) { return v * 3; }\n"
        "int cs_net_rounded(int v, int to) { return v * 3 / to * to; }",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _cxx(
        "inline_became_constexpr",
        "constexpr_added",
        "cells",
        "keeps",
        "accepts",
        "constexpr allows a call in more places and changes no value",
        "constexpr int cs_cells(int w, int h) { return w * h; }",
    ),
)

FAMILIES = (
    Family("c_constants", "cn", "c", C_FIXTURES, C_EDITS),
    Family("cxx_constants", "cs", "c++", CXX_FIXTURES, CXX_EDITS),
)
