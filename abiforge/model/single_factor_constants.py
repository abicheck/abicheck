"""Constant expression, initializer and literal witnesses."""

from .single_factor_edits import HeaderEdit

# One public integral constant per primary grammar head. The unchanged client
# observes its old value, including for same-type operator replacements.
_CONSTANT_EDITS = (
    ("additive-expression", "7 + 2", "7 - 2", 9),
    ("multiplicative-expression", "8 * 2", "8 / 2", 16),
    ("shift-expression", "8 << 1", "8 >> 1", 16),
    ("and-expression", "7 & 2", "7 & 1", 2),
    ("exclusive-or-expression", "7 ^ 2", "7 ^ 1", 5),
    ("inclusive-or-expression", "4 | 2", "4 | 1", 6),
    ("relational-expression", "2 < 3", "2 > 3", 1),
    ("equality-expression", "2 == 3", "2 != 3", 0),
    ("logical-and-expression", "true && false", "true && true", 0),
    ("logical-or-expression", "false || true", "false || false", 1),
    ("conditional-expression", "true ? 4 : 5", "false ? 4 : 5", 4),
    ("unary-operator", "-4", "+4", -4),
    ("fractional-constant", "1.5 == 1.5", "1.25 == 1.5", 1),
    ("exponent-part", "1e2", "1e1", 100),
    ("sign", "1e+1 == 10", "1e-1 == 10", 1),
    ("digit-sequence", "125", "105", 125),
    ("nonzero-digit", "43", "73", 43),
    ("hexadecimal-digit", "0xAF", "0xAE", 175),
    ("octal-digit", "075", "072", 61),
    ("s-char-sequence", '"ab"[1]', '"ac"[1]', "'b'"),
    ("r-char-sequence", 'R"(ax)"[1]', 'R"(az)"[1]', "'x'"),
    ("boolean-literal", "true", "false", 1),
    ("decimal-literal", "12", "13", 12),
    ("octal-literal", "012", "013", 10),
    ("hexadecimal-literal", "0x12", "0x13", 18),
    ("character-literal", "'a'", "'b'", "'a'"),
    ("simple-escape-sequence", r"'\n'", r"'\t'", r"'\n'"),
    ("octal-escape-sequence", r"'\012'", r"'\013'", 10),
    ("hexadecimal-escape-sequence", r"'\x12'", r"'\x13'", 18),
)

HEADERS = tuple(
    HeaderEdit(
        f"constant-{head}",
        head,
        f"constexpr int value = {before};",
        f"constexpr int value = {after};",
        f'static_assert(value == {expected}, "public value changed");',
    )
    for head, before, after, expected in _CONSTANT_EDITS
)


# A typed pointer exposes literal type changes even when the value is preserved.
_LITERAL_TYPES = (
    ("unsigned-suffix", "1U", "1", "unsigned int"),
    ("long-suffix", "1L", "1", "long"),
    ("long-long-suffix", "1LL", "1L", "long long"),
    ("integer-suffix", "1UL", "1U", "unsigned long"),
    ("encoding-prefix", "u'a'", "U'a'", "char16_t"),
)

HEADERS += tuple(
    HeaderEdit(
        f"literal-type-{head}",
        head,
        f"constexpr auto value = {before};",
        f"constexpr auto value = {after};",
        f"const {old_type}* use(){{return &value;}}",
    )
    for head, before, after, old_type in _LITERAL_TYPES
) + (
    HeaderEdit(
        "raw-delimiter-control",
        "d-char-sequence",
        'constexpr char value = R"left(x)left"[0];',
        'constexpr char value = R"right(x)right"[0];',
        """static_assert(value == 'x', "raw string contents");""",
        compatible=True,
    ),
)


# Keep declarations and clients identical on both sides. Only the return
# expression changes, so a compiler rejection isolates the observed value.
_FUNCTION_EXPRESSIONS = (
    ("cast-expression", "", "(int)3.5", "(bool)3.5", 3),
    ("expression", "", "(1, 2)", "(2, 1)", 2),
    ("primary-expression", "", "(2 + 3) * 4", "2 + 3 * 4", 20),
    ("unary-expression", "", "sizeof(char)", "sizeof(int)", 1),
    ("type-id", "", "sizeof(char[3])", "sizeof(char[4])", 3),
    (
        "expression-list",
        "constexpr int sub(int a,int b){return a-b;}",
        "sub(8, 3)",
        "sub(3, 8)",
        5,
    ),
    (
        "noexcept-expression",
        "void safe() noexcept; void other();",
        "noexcept(safe())",
        "noexcept(other())",
        1,
    ),
    (
        "pointer-literal",
        "constexpr int value=0;",
        "nullptr == &value",
        "&value == &value",
        0,
    ),
    (
        "pm-expression",
        "struct S { int x,y; }; constexpr S s={2,5};",
        "s.*(&S::x)",
        "s.*(&S::y)",
        2,
    ),
    (
        "qualified-id",
        "namespace api { enum { first=1, second=2 }; }",
        "api::first",
        "api::second",
        1,
    ),
    (
        "nested-name-specifier",
        "struct A{enum{v=3};}; struct B{enum{v=9};};",
        "A::v",
        "B::v",
        3,
    ),
    (
        "template-argument-list",
        "template<int A,int B> struct S{enum{v=A-B};};",
        "S<5,2>::v",
        "S<2,5>::v",
        3,
    ),
    ("braced-init-list", "struct S{int x,y;};", "S{7,9}.x", "S{9,7}.x", 7),
    ("throw-expression", "", "enabled ? 2 : throw 3", "enabled ? throw 3 : 2", 2),
)

HEADERS += tuple(
    HeaderEdit(
        f"function-value-{head}",
        head,
        f"{prefix}\nconstexpr int f(bool enabled){{return {before};}}",
        f"{prefix}\nconstexpr int f(bool enabled){{return {after};}}",
        f'static_assert(f(true) == {expected}, "function value");',
    )
    for head, prefix, before, after, expected in _FUNCTION_EXPRESSIONS
)


# Read the resulting subobjects at compile time. Member initialization order
# follows declaration order even when the initializer list is reordered.
_CONSTRUCTOR_EDITS = (
    ("ctor-initializer", "int x=4;", ":x(7)", "", "s.x == 7", False),
    ("mem-initializer", "int x;", ":x(8)", ":x(9)", "s.x == 8", False),
    ("mem-initializer-id", "int x=1,y=1;", ":x(7)", ":y(7)", "s.x == 7", False),
    (
        "mem-initializer-list",
        "int x,y;",
        ":x(4),y(x+1)",
        ":y(x+1),x(4)",
        "s.x == 4 && s.y == 5",
        True,
    ),
)

HEADERS += tuple(
    HeaderEdit(
        f"constructor-{head}",
        head,
        f"struct S{{{members} constexpr S(){before}{{}}}};",
        f"struct S{{{members} constexpr S(){after}{{}}}};",
        f'constexpr S s{{}}; static_assert({check}, "subobject value");',
        compatible=compatible,
    )
    for head, members, before, after, check, compatible in _CONSTRUCTOR_EDITS
)


_LITERAL_OPERATORS = (
    ("literal-operator-id", "unsigned long long", "3_a", "3_a", "_b"),
    ("ud-suffix", "unsigned long long", "3_a", "3_b", "_a"),
    ("user-defined-character-literal", "char", "'a'_a", "'b'_a", "_a"),
    ("user-defined-integer-literal", "unsigned long long", "2_a", "3_a", "_a"),
    ("user-defined-literal", "long double", "2.0_a", "3.0_a", "_a"),
)
HEADERS += tuple(
    HeaderEdit(
        f"operator-{head}",
        head,
        f'constexpr int operator"" _a({arg} x){{return int(x);}}\n#define VALUE {old}',
        f'constexpr int operator"" {suffix}({arg} x){{return int(x);}}\n#define VALUE {new}',
        f'static_assert(VALUE=={old.split("_")[0]},"literal result");',
    )
    for head, arg, old, new, suffix in _LITERAL_OPERATORS
) + (
    HeaderEdit(
        "string-literal-operator-length",
        "user-defined-string-literal",
        'constexpr auto operator"" _len(const char*,decltype(sizeof(0)) n)->decltype(n){return n;}\n#define VALUE "ab"_len',
        'constexpr auto operator"" _len(const char*,decltype(sizeof(0)) n)->decltype(n){return n;}\n#define VALUE "abc"_len',
        'static_assert(VALUE==2,"length");',
    ),
)
