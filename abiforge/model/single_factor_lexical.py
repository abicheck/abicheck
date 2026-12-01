"""Attribute and lexical witnesses."""

from .single_factor_edits import HeaderEdit

# GCC's aligned attribute makes a parsed attribute observable via alignof.
# Unknown scoped attributes in the control are ignored on this profile.
_ALIGNMENTS = (
    ("attribute", "[[gnu::aligned(16)]]", "[[gnu::aligned(8)]]", 16),
    ("attribute-argument-clause", "[[gnu::aligned(32)]]", "[[gnu::aligned(4)]]", 32),
    ("attribute-list", "[[gnu::unused,gnu::aligned(8)]]", "[[gnu::unused]]", 8),
    ("attribute-namespace", "[[gnu::aligned(8)]]", "[[example::aligned(8)]]", 8),
    ("attribute-scoped-token", "[[gnu::aligned(8)]]", "[[gnu::unused]]", 8),
    ("attribute-specifier", "alignas(16)", "alignas(4)", 16),
    ("attribute-specifier-seq", "alignas(8) alignas(16)", "alignas(8)", 16),
    ("attribute-token", "[[gnu::packed]]", "[[gnu::unused]]", 1),
    ("balanced-token", "[[gnu::aligned((8))]]", "[[gnu::aligned((4))]]", 8),
    ("balanced-token-seq", "[[gnu::aligned(2 * 8)]]", "[[gnu::aligned(2 * 4)]]", 16),
)
HEADERS = tuple(
    HeaderEdit(
        f"class-{head}",
        head,
        f"struct {before} S{{int x;}};",
        f"struct {after} S{{int x;}};",
        f'static_assert(alignof(S)=={alignment},"alignment");',
    )
    for head, before, after, alignment in _ALIGNMENTS
) + (
    HeaderEdit(
        "standalone-attribute-control",
        "attribute-declaration",
        "[[example::annotation]]; struct S{};",
        "[[]]; struct S{};",
        "S value;",
        True,
    ),
    HeaderEdit(
        "empty-assembly-control",
        "asm-definition",
        'asm(""); struct S{};',
        'asm(" "); struct S{};',
        "S value;",
        True,
        through=2017,
    ),
)

_LEXICAL_VALUES = (
    ("c-char", "'A'", "'Z'", "'A'", 2014),
    ("c-char-sequence", r"'\101'", r"'\102'", 65, None),
    ("digit", "20", "21", 20, None),
    ("escape-sequence", r"'\t'", r"'\n'", r"'\t'", None),
    ("hex-quad", r"U'\u03B1'", r"U'\u03B2'", "0x3B1", None),
    ("integer-literal", "255", "0x10", 255, None),
    ("literal", "true", "12", 1, None),
    ("r-char", 'R"(1)"[0]', 'R"(2)"[0]', "'1'", 2014),
    ("raw-string", r'R"(\n)"[0]', r'"\n"[0]', r"'\\'", None),
    ("s-char", '"x"[0]', '"y"[0]', "'x'", 2014),
    ("string-literal", 'sizeof("ab")', 'sizeof("a")', 3, None),
    ("universal-character-name", r"U'\U0001F600'", r"U'\U0001F601'", "0x1F600", None),
)
HEADERS += tuple(
    HeaderEdit(
        f"lexical-{head}",
        head,
        f"constexpr int v={before};",
        f"constexpr int v={after};",
        f'static_assert(v=={expected},"value");',
        through=through,
    )
    for head, before, after, expected, through in _LEXICAL_VALUES
) + (
    HeaderEdit(
        "raw-delimiter-character",
        "d-char",
        'constexpr char c=R"A(a)A"[0];',
        'constexpr char c=R"B(a)B"[0];',
        """static_assert(c=='a',"content");""",
        True,
        through=2014,
    ),
    HeaderEdit(
        "rename-identifier",
        "identifier",
        "extern int count;",
        "extern int total;",
        "int* p=&count;",
    ),
    HeaderEdit(
        "identifier-initial-character",
        "identifier-nondigit",
        "extern int X2;",
        "extern int Y2;",
        "int* p=&X2;",
        through=2020,
    ),
    HeaderEdit(
        "change-nondigit",
        "nondigit",
        "extern int tag_a;",
        "extern int tag_b;",
        "int* p=&tag_a;",
    ),
    HeaderEdit(
        "qualified-name-token",
        "token",
        "struct S{using T=int;}; using V=S::T;",
        "struct S{using T=int;}; using V=S;",
        "V v=1;",
    ),
    HeaderEdit(
        "replace-id-expression",
        "id-expression",
        "constexpr int a=1,b=2,v=a;",
        "constexpr int a=1,b=2,v=b;",
        'static_assert(v==1,"value");',
    ),
    HeaderEdit(
        "rename-unqualified-reference",
        "unqualified-id",
        "int read();\n#define GET read",
        "int read();\n#define GET value",
        "int use(){return GET();}",
    ),
)
