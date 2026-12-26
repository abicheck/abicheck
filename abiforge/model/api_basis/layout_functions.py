"""Free functions of the ``cxx_layout`` family, and their edits."""

from __future__ import annotations

from abiforge.model.api_basis.core import ApiEdit, Fixture
from abiforge.model.api_basis.layout_edits import edit, swap

FIXTURES: dict[str, Fixture] = {}
_EDITS: list[ApiEdit] = []


def _function(header: str, client: str, source: str) -> Fixture:
    return Fixture("function", header, client, source)


FIXTURES |= {
    "scale": _function(
        "int ly_scale(int v);",
        "r += ly_scale(3);",
        "int ly_scale(int v) { return 2 * v; }",
    ),
    "total": _function(
        "int ly_total(const int *v, int n);",
        "int v[2] = { 3, 4 }; r += ly_total(v, 2);",
        "int ly_total(const int *v, int n) "
        "{ int s = 0; while (n) s += v[--n]; return s; }",
    ),
    "length": _function(
        "int ly_length(char *s);",
        'char s[] = "abc"; r += ly_length(s);',
        "int ly_length(char *s) { int n = 0; while (s[n]) ++n; return n; }",
    ),
    "clear": _function(
        'extern "C" int ly_clear(char *to, int size);',
        "char b[4]; r += ly_clear(b, sizeof b) + b[3];",
        'extern "C" int ly_clear(char *to, int size) '
        "{ for (int i = 0; i < size; ++i) to[i] = 0; return size; }",
    ),
    "retry": _function(
        "int ly_retry(int v, int times = 5);",
        "r += ly_retry(3);",
        "int ly_retry(int v, int times) { return v * times; }",
    ),
    "half": _function(
        "int ly_half(int v);",
        "r += ly_half(80);",
        "int ly_half(int v) { return v / 2; }",
    ),
    "table": _function(
        "const int *ly_table();",
        "const int *t = ly_table(); r += t[1];",
        "static const int s_table[] = { 3, 4 };\n"
        "const int *ly_table() { return s_table; }",
    ),
    "name": _function(
        "char *ly_name();",
        "char *n = ly_name(); n[0] = 'b'; r += n[0] + n[1];",
        'static char s_name[] = "ac";\nchar *ly_name() { return s_name; }',
    ),
    "title": _function(
        "const char *ly_title();",
        "const char *t = ly_title(); r += t[0] + t[1];",
        'static char s_title[] = "ac";\nconst char *ly_title() { return s_title; }',
    ),
    "log": _function(
        "int ly_log(const char *text, int v);",
        'r += ly_log("x", 3);',
        "#include <stdarg.h>\nint ly_log(const char *text, int v) { return text[0] + v; }",
    ),
    "twice": _function(
        "inline int ly_twice(int v) { return 2 * v; }", "r += ly_twice(4);", ""
    ),
}

_NAME = "The Itanium name holds the parameter types"


def _func(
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
        name, f"function/{cls}", fixture, outcome, why, text, kinds, any_of, verdict_max
    )


_REMOVED = "FUNC_REMOVED|FUNC_REMOVED_ELF_ONLY|FUNC_PARAMS_CHANGED"

_EDITS += [
    _func(
        "called_parameter_retyped",
        "param_retyped",
        "scale",
        "breaks/accepts",
        f"{_NAME}; int converts to double",
        (
            "int ly_scale(double v);",
            "int ly_scale(double v) { return (int)(2 * v); }",
        ),
        any_of=_REMOVED,
    ),
    _func(
        "called_parameter_pointer_level_changed",
        "param_pointer_level",
        "total",
        "breaks/rejects",
        f"{_NAME}; an int * does not convert to const int *const *",
        (
            "int ly_total(const int *const *v, int n);",
            "int ly_total(const int *const *v, int n) "
            "{ int s = 0; while (n) s += *v[--n]; return s; }",
        ),
        any_of=f"{_REMOVED}|PARAM_POINTER_LEVEL_CHANGED",
    ),
    _func(
        "called_parameter_pointee_const_added",
        "param_pointee_cv",
        "length",
        "breaks/accepts",
        f"{_NAME}, const of a pointee included; char * converts to const char *",
        swap(FIXTURES["length"], ("char *s", "const char *s")),
        any_of=f"{_REMOVED}|PARAM_POINTEE_QUALIFIER_ADDED",
    ),
    _func(
        "called_parameter_became_const",
        "param_qualifier_change",
        "scale",
        "keeps/accepts",
        "[dcl.fct]/5: a parameter's own const is not part of the function type",
        ("int ly_scale(const int v);", "int ly_scale(const int v) { return 2 * v; }"),
    ),
    _func(
        "called_parameters_reordered",
        "params_reordered",
        "clear",
        "breaks/rejects",
        "Same C name, other registers; a pointer does not convert to int",
        swap(FIXTURES["clear"], ("char *to, int size", "int size, char *to")),
        "FUNC_PARAMS_CHANGED",
    ),
    _func(
        "used_default_argument_changed",
        "default_argument_changed",
        "retry",
        "keeps/differs",
        "The caller passes the default it was compiled with",
        ("int ly_retry(int v, int times = 6);", None),
        "PARAM_DEFAULT_VALUE_CHANGED",
    ),
    _func(
        "used_default_argument_removed",
        "default_argument_changed",
        "retry",
        "keeps/rejects",
        "The caller passes the default it was compiled with; now it must name one",
        ("int ly_retry(int v, int times);", None),
        "PARAM_DEFAULT_VALUE_REMOVED",
    ),
    _func(
        "called_return_retyped",
        "return_retyped",
        "half",
        "breaks/accepts",
        "Same name, but the result is in an SSE register",
        ("double ly_half(int v);", "double ly_half(int v) { return v / 2.0; }"),
        "FUNC_RETURN_CHANGED",
    ),
    _func(
        "called_return_pointer_level_changed",
        "return_pointer_level",
        "table",
        "breaks/rejects",
        "Same name and register, but the client reads a pointer as an int",
        (
            "const int *const *ly_table();",
            "static const int s_table[] = { 3, 4 };\n"
            "static const int *const s_rows[] = { s_table, s_table + 1 };\n"
            "const int *const *ly_table() { return s_rows; }",
        ),
        any_of="RETURN_POINTER_LEVEL_CHANGED|FUNC_RETURN_CHANGED",
    ),
    _func(
        "called_return_pointee_const_added",
        "return_pointee_cv",
        "name",
        "keeps/rejects",
        "The return type is not in the name; const char * does not convert to char *",
        swap(FIXTURES["name"], ("char *ly_name", "const char *ly_name")),
        "FUNC_RETURN_POINTEE_QUALIFIER_ADDED",
    ),
    _func(
        "called_return_pointee_const_removed",
        "return_pointee_cv",
        "title",
        "keeps/accepts",
        "The return type is not in the name; char * converts to const char *. "
        "A client that stores the function in a const char *(*)() is rejected",
        swap(FIXTURES["title"], ("const char *ly_title", "char *ly_title")),
        "FUNC_RETURN_POINTEE_QUALIFIER_REMOVED",
        verdict_max="COMPATIBLE_WITH_RISK",
    ),
    _func(
        "called_function_became_variadic",
        "variadic_change",
        "log",
        "breaks/accepts",
        "The Itanium name of a variadic function ends in z",
        (
            "int ly_log(const char *text, ...);",
            "#include <stdarg.h>\nint ly_log(const char *text, ...) "
            "{ va_list a; va_start(a, text); int v = va_arg(a, int); va_end(a); "
            "return text[0] + v; }",
        ),
        any_of=f"{_REMOVED}|FUNC_VARIADIC_ADDED",
    ),
    _func(
        "called_function_became_noexcept",
        "exception_spec_change",
        "scale",
        "keeps/accepts",
        "Itanium C++ ABI 5.1.5.3: a function's own name has no exception spec",
        (
            "int ly_scale(int v) noexcept;",
            "int ly_scale(int v) noexcept { return 2 * v; }",
        ),
        "FUNC_NOEXCEPT_ADDED",
    ),
    _func(
        "called_function_became_extern_c",
        "language_linkage_change",
        "scale",
        "breaks/accepts",
        "[dcl.link]: a C function's symbol is its plain name",
        (
            'extern "C" int ly_scale(int v);',
            'extern "C" int ly_scale(int v) { return 2 * v; }',
        ),
        any_of="FUNC_LANGUAGE_LINKAGE_CHANGED|FUNC_REMOVED",
    ),
    _func(
        "called_inline_function_outlined",
        "became_out_of_line",
        "twice",
        "keeps/accepts",
        "The old client carries its own copy; the new one imports the function",
        ("int ly_twice(int v);", "int ly_twice(int v) { return 2 * v; }"),
        any_of="FUNC_LOST_INLINE|FUNC_ADDED",
    ),
    _func(
        "called_function_lost_definition",
        "export_declaration_mismatch",
        "scale",
        "breaks/rejects",
        "The declaration is still there; the symbol is not, so neither links",
        (None, "static int ly_unused_scale(int v) { return 2 * v; }"),
        any_of=f"FUNC_VISIBILITY_CHANGED|PUBLIC_NOT_EXPORTED|{_REMOVED}",
    ),
    _func(
        "called_function_renamed",
        "function_renamed",
        "scale",
        "breaks/rejects",
        "The old name is in no header and no symbol table",
        swap(FIXTURES["scale"], ("ly_scale", "ly_rescale")),
        any_of="FUNC_LIKELY_RENAMED|FUNC_REMOVED",
    ),
]

EDITS: tuple[ApiEdit, ...] = tuple(_EDITS)
