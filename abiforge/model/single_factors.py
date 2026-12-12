"""C++ single-parameter replacements and GCC single-option layout witnesses."""

from .coroutine_bodies import COROUTINE_HEADERS
from .single_factor_constants import HEADERS as CONSTANTS_HEADERS
from .single_factor_declarations import HEADERS as DECLARATIONS_HEADERS
from .single_factor_edits import HeaderEdit, ParameterEdit, applies_in as applies_in
from .single_factor_lexical import HEADERS as LEXICAL_HEADERS
from .single_factor_modern import MODERN_HEADERS
from .single_factor_preprocessing import HEADERS as PREPROCESSING_HEADERS
from .single_factor_statements import HEADERS as STATEMENTS_HEADERS

# Both sides share these definitions. Every edit replaces just one public
# parameter spelling, leaving the surrounding calling context fixed.
TYPES = """
struct Record { int data; int method(); };
struct Other { int data; int method(); };
union Choice { int i; float f; };
enum Plain { first };
enum class Scoped { first };
template<class T> struct Box { T value; };
using Integer = int;
"""

FUNDAMENTALS = (
    "bool",
    "char",
    "signed char",
    "unsigned char",
    "wchar_t",
    "char16_t",
    "char32_t",
    "short",
    "unsigned short",
    "int",
    "unsigned int",
    "long",
    "unsigned long",
    "long long",
    "unsigned long long",
    "float",
    "double",
    "long double",
    "decltype(nullptr)",
    "void",
    "char8_t",
)

PARAMETERS = tuple(
    ParameterEdit(
        t,
        t,
        "unsigned int" if t == "int" else "int",
        "decltype-specifier" if t == "decltype(nullptr)" else "simple-type-specifier",
        since=2020 if t == "char8_t" else 2011,
    )
    for t in FUNDAMENTALS
) + (
    ParameterEdit("record", "Record", "Other", "class-specifier"),
    ParameterEdit("union", "Choice", "Record", "class-specifier"),
    ParameterEdit("enum", "Plain", "int", "enum-specifier"),
    ParameterEdit("scoped-enum", "Scoped", "Plain", "enum-specifier"),
    ParameterEdit("pointer", "int*", "long*", "ptr-operator"),
    ParameterEdit("pointer-cv", "const int*", "int*", "cv-qualifier"),
    ParameterEdit("reference", "int&", "const int&", "ptr-operator"),
    ParameterEdit("rvalue-reference", "int&&", "int&", "ptr-operator"),
    ParameterEdit("array-reference", "int(&)[2]", "int(&)[3]", "noptr-declarator"),
    ParameterEdit(
        "data-member-pointer", "int Record::*", "int Other::*", "ptr-operator"
    ),
    ParameterEdit(
        "method-pointer",
        "int(Record::*)()",
        "int(Record::*)() const",
        "parameters-and-qualifiers",
    ),
    ParameterEdit(
        "callback", "int(*)(int)", "int(*)(long)", "parameters-and-qualifiers"
    ),
    ParameterEdit("template-argument", "Box<int>", "Box<long>", "simple-template-id"),
    ParameterEdit(
        "noexcept-callback",
        "int(*)() noexcept",
        "int(*)()",
        "noexcept-specifier",
        since=2017,
    ),
    ParameterEdit("alias", "Integer", "int", "alias-declaration", True),
    ParameterEdit("top-level-cv", "const int", "int", "cv-qualifier", True),
    ParameterEdit("array-adjustment", "int[4]", "int*", "noptr-declarator", True),
    ParameterEdit(
        "function-adjustment",
        "int(int)",
        "int(*)(int)",
        "parameters-and-qualifiers",
        True,
    ),
)

# Each profile differs from the baseline by one driver argument.
# The observed contract is limited to the public layout and scalar facts.
OPTIONS = {
    "-fshort-enums": True,
    "-fshort-wchar": True,
    "-funsigned-char": True,
    "-fpack-struct": True,
    "-fpack-struct=2": True,
    "-fpack-struct=4": True,
    "-mlong-double-64": True,
    "-malign-double": False,
    "-fsigned-char": False,
    "-O0": False,
    "-O1": False,
    "-O2": False,
    "-O3": False,
    "-Os": False,
    "-fno-exceptions": False,
    "-fno-rtti": False,
    "-fno-inline": False,
    "-fstrict-aliasing": False,
    "-fno-strict-aliasing": False,
    "-fPIC": False,
    "-funsigned-bitfields": True,
    "-fsigned-bitfields": False,
}


HEADERS = (
    HeaderEdit(
        "default-argument",
        "parameter-declaration",
        "void f(int=0);",
        "void f(int);",
        "void use(){ f(); }",
    ),
    HeaderEdit(
        "deleted-function",
        "function-definition",
        "void f(int);",
        "void f(int)=delete;",
        "void use(){ f(0); }",
    ),
    HeaderEdit(
        "access",
        "access-specifier",
        "struct S{public: int x;};",
        "struct S{private: int x;};",
        "int use(S s){return s.x;}",
    ),
    HeaderEdit(
        "public-base",
        "base-specifier",
        "struct B{}; struct S:public B{};",
        "struct B{}; struct S:private B{};",
        "B* use(S* p){return p;}",
    ),
    HeaderEdit(
        "final-class",
        "class-virt-specifier",
        "struct B{};",
        "struct B final{};",
        "struct D:B{};",
        through=2023,
    ),
    HeaderEdit(
        "final-class-property",
        "class-property-specifier",
        "struct B{};",
        "struct B final{};",
        "struct D:B{};",
        since=2026,
    ),
    HeaderEdit(
        "final-method",
        "virt-specifier",
        "struct B{virtual void f();};",
        "struct B{virtual void f() final;};",
        "struct D:B{void f() override;};",
    ),
    HeaderEdit(
        "lvalue-receiver",
        "ref-qualifier",
        "struct S{void f() &;};",
        "struct S{void f() &&;};",
        "void use(S& s){s.f();}",
    ),
    HeaderEdit(
        "namespace",
        "namespace-definition",
        "namespace a{int f();}",
        "namespace b{int f();}",
        "int use(){return a::f();}",
    ),
    HeaderEdit(
        "using-overload",
        "using-declaration",
        "struct B{void f();}; struct D:B{using B::f; void f(int);};",
        "struct B{void f();}; struct D:B{void f(int);};",
        "void use(D d){d.f();}",
    ),
    HeaderEdit(
        "enum-constant",
        "enumerator-definition",
        "enum E { value=3 };",
        "enum E { value=4 };",
        'static_assert(value==3,"value");',
    ),
    HeaderEdit(
        "unnamed-enum-constant",
        "enumerator-definition",
        "enum { omp_unassigned_thread = -2 };",
        "enum { omp_unassigned_thread = -3 };",
        "static_assert(omp_unassigned_thread == -2);",
        since=2017,
    ),
    HeaderEdit(
        "unnamed-enum-implicit-value",
        "enumerator-definition",
        "namespace api { enum { initial = 5, next }; }",
        "namespace api { enum { initial = 6, next }; }",
        "static_assert(api::next == 6);",
        since=2017,
    ),
    HeaderEdit(
        "unnamed-enum-folded-bool",
        "enumerator-definition",
        "namespace api { enum { enabled = \"ab\"[1] == 'b', next, reset = false }; }",
        "namespace api { enum { enabled = \"ab\"[1] == 'a', next, reset = false }; }",
        "static_assert(api::enabled == 1 && api::next == 2 && api::reset == 0);",
        since=2017,
    ),
    HeaderEdit(
        "unnamed-enum-regroup",
        "enum-specifier",
        "namespace api { enum { first = 2, second = 4 }; }",
        "namespace api { enum { first = 2 }; enum { second = 4 }; }",
        "static_assert(api::first == 2 && api::second == 4);",
        compatible=True,
        since=2017,
    ),
    HeaderEdit(
        "unnamed-enum-underlying-size",
        "enum-base",
        "struct Pool { enum : unsigned char { version = 1 }; };",
        "struct Pool { enum { version = 1 }; };",
        "static_assert(Pool::version == 1 && sizeof(Pool::version) == 1);",
        since=2017,
    ),
    HeaderEdit(
        "unnamed-enum-instantiated-width",
        "enum-base",
        "template<class T> struct Pool { enum { version = 1 } phase; }; "
        "using Selected = Pool<int>; static_assert(sizeof(Selected) > 0);",
        "template<class T> struct Pool { enum : unsigned char { version = 1 } phase; }; "
        "using Selected = Pool<int>; static_assert(sizeof(Selected) > 0);",
        "static_assert(Selected::version == 1 && sizeof(Selected::phase) == 4);",
        since=2017,
    ),
    HeaderEdit(
        "declared-header-reserved-types",
        "class-specifier",
        "namespace vendor { enum class __Mask { output = 4 }; struct __State { int value; }; }",
        "namespace vendor { enum class __Mask { output = 8 }; struct __State {}; }",
        "static_assert(static_cast<int>(vendor::__Mask::output) == 4); "
        "int read(vendor::__State state) { return state.value; }",
        since=2017,
    ),
    HeaderEdit(
        "alignment",
        "alignment-specifier",
        "struct alignas(8) S{char x;};",
        "struct alignas(16) S{char x;};",
        'static_assert(alignof(S)==8,"alignment");',
    ),
    HeaderEdit(
        "constexpr-function",
        "decl-specifier",
        "constexpr int f(){return 2;}",
        "inline int f(){return 2;}",
        'static_assert(f()==2,"constant expression");',
    ),
    HeaderEdit(
        "template-default",
        "template-parameter",
        "template<class T=int> struct S{};",
        "template<class T> struct S{};",
        "S<> s;",
    ),
    HeaderEdit(
        "explicit-conversion",
        "function-specifier",
        "struct S{S(int);};",
        "struct S{explicit S(int);};",
        "S use(){return 1;}",
    ),
    HeaderEdit(
        "inline-body-control",
        "compound-statement",
        "inline int f(){return 2;}",
        "inline int f(){return 1+1;}",
        "int use(){return f();}",
        True,
    ),
    HeaderEdit(
        "rename-parameter-control",
        "parameter-declaration",
        "void f(int x);",
        "void f(int y);",
        "void use(){f(3);}",
        True,
    ),
    HeaderEdit(
        "deduction-guide",
        "deduction-guide",
        "template<class T>struct S{S(int);}; S(int)->S<long>;",
        "template<class T>struct S{S(int);}; S(int)->S<int>;",
        "S<long> use(){return S(1);}",
        since=2017,
    ),
    HeaderEdit(
        "remove-deduction-guide",
        "deduction-guide",
        "template<class T>struct S{S(T);}; template<class U> S(U)->S<long>;",
        "template<class T>struct S{S(T);};",
        "S<long> use(){return S(1);}",
        since=2017,
    ),
    HeaderEdit(
        "rename-deduction-guide-parameter",
        "deduction-guide",
        "template<class T>struct S{S(T);}; template<class U> S(U)->S<U>;",
        "template<class T>struct S{S(T);}; template<class V> S(V)->S<V>;",
        "S<int> use(){return S(1);}",
        True,
        since=2017,
    ),
    HeaderEdit(
        "tighten-deduction-guide-constraint",
        "deduction-guide",
        "template<class T>struct S{S(T);}; "
        "template<class U> requires(sizeof(U)>1) S(U)->S<short>;",
        "template<class T>struct S{S(T);}; "
        "template<class U> requires(sizeof(U)>8) S(U)->S<short>;",
        "static_assert(__is_same(decltype(S(3)), S<short>));",
        since=2020,
    ),
    HeaderEdit(
        "make-deduction-guide-explicit",
        "deduction-guide",
        "template<class T>struct S{S(int);}; S(int)->S<long>;",
        "template<class T>struct S{S(int);}; explicit S(int)->S<long>;",
        "S witness = 3; static_assert(__is_same(decltype(witness), S<long>));",
        since=2017,
    ),
    HeaderEdit(
        "rename-constrained-deduction-guide-parameter",
        "deduction-guide",
        "template<class T>struct S{S(T);}; "
        "template<class U> requires(sizeof(U)>1) S(U)->S<short>;",
        "template<class T>struct S{S(T);}; "
        "template<class V> requires(sizeof(V)>1) S(V)->S<short>;",
        "static_assert(__is_same(decltype(S(3)), S<short>));",
        True,
        since=2020,
    ),
    HeaderEdit(
        "document-deduction-guide-concept",
        "deduction-guide",
        "/// A previous description.\n"
        "template<class T> concept Eligible = sizeof(T) > 1;\n"
        "template<class T>struct S{S(T);}; template<Eligible T> S(T)->S<short>;",
        "/// A revised description.\n"
        "template<class T> concept Eligible = sizeof(T) > 1;\n"
        "template<class T>struct S{S(T);}; template<Eligible T> S(T)->S<short>;",
        "static_assert(__is_same(decltype(S(3)), S<short>));",
        True,
        since=2020,
    ),
    HeaderEdit(
        "make-deduction-guide-conditionally-implicit",
        "deduction-guide",
        "template<class T>struct S{S(int);}; S(int)->S<long>;",
        "template<class T>struct S{S(int);}; explicit(false) S(int)->S<long>;",
        "S witness = 3; static_assert(__is_same(decltype(witness), S<long>));",
        True,
        since=2020,
    ),
    HeaderEdit(
        "constraint",
        "requires-clause",
        "template<class T> requires(sizeof(T)>=1) void f(T);",
        "template<class T> requires(sizeof(T)>1) void f(T);",
        "void use(){f(char{});}",
        since=2020,
    ),
    HeaderEdit(
        "concept",
        "concept-definition",
        "template<class T> concept C=sizeof(T)>=1;",
        "template<class T> concept C=sizeof(T)>1;",
        "static_assert(C<char>);",
        since=2020,
    ),
    HeaderEdit(
        "designated-init",
        "designated-initializer-clause",
        "struct S{int x,y;};",
        "struct S{int y,x;};",
        "S s{.x=1,.y=2};",
        since=2020,
    ),
    HeaderEdit(
        "embedded-union-member-type",
        "member-declaration",
        "struct Tensor { union { unsigned long long id; double spare[4]; } layout; };",
        "struct Tensor { union { double id; double spare[4]; } layout; };",
        'static_assert(__is_same(decltype(Tensor{}.layout.id), unsigned long long), "id type");',
    ),
    HeaderEdit(
        "embedded-union-remove-member",
        "member-declaration",
        "struct Tensor { union { int id; double spare[4]; } layout; };",
        "struct Tensor { union { double spare[4]; } layout; };",
        "int use(Tensor t) { return t.layout.id; }",
    ),
    HeaderEdit(
        "embedded-union-add-member",
        "member-declaration",
        "struct Tensor { union { double spare[4]; } layout; };",
        "struct Tensor { union { int id; double spare[4]; } layout; };",
        "double use(Tensor t) { return t.layout.spare[0]; }",
        compatible=True,
    ),
    HeaderEdit(
        "embedded-union-bitfield-width",
        "member-declaration",
        "struct Tensor { union { unsigned id : 7; double spare[4]; } layout; };",
        "struct Tensor { union { unsigned id : 3; double spare[4]; } layout; };",
        'constexpr Tensor t{{99}}; static_assert(t.layout.id == 99, "id value");',
    ),
)

# Distinct client contexts for one library edit. The runtime-only client
# remains valid even when other clients lose constant evaluation.
_CONSTANT = "constexpr int f(){return 2;}"
_RUNTIME = "inline int f(){return 2;}"
HEADERS += (
    HeaderEdit(
        "constexpr-enum-initializer",
        "constant-expression",
        _CONSTANT,
        _RUNTIME,
        "enum E { e=f() };",
    ),
    HeaderEdit(
        "constexpr-template-argument",
        "template-argument",
        _CONSTANT,
        _RUNTIME,
        "template<int> struct Tag {}; Tag<f()> t;",
    ),
    HeaderEdit(
        "constexpr-case-label",
        "labeled-statement",
        _CONSTANT,
        _RUNTIME,
        "int use(int x){switch(x){case f():return 1;}return 0;}",
    ),
    HeaderEdit(
        "constexpr-static-assert-control",
        "static_assert-declaration",
        _CONSTANT,
        "constexpr int f(){return 1+1;}",
        'static_assert(f()==2,"value");',
        True,
    ),
    HeaderEdit(
        "constexpr-runtime-client",
        "postfix-expression",
        _CONSTANT,
        _RUNTIME,
        "int use(){return f();}",
        True,
    ),
    HeaderEdit(
        "constexpr-gained",
        "constant-expression",
        _RUNTIME,
        _CONSTANT,
        "int use(){return f();}",
        True,
    ),
    HeaderEdit(
        "constexpr-bound-control",
        "constant-expression",
        _CONSTANT,
        "constexpr int f(){return 2U;}",
        "using A=int[f()];",
        True,
    ),
)

HEADERS += (
    CONSTANTS_HEADERS
    + DECLARATIONS_HEADERS
    + STATEMENTS_HEADERS
    + PREPROCESSING_HEADERS
    + LEXICAL_HEADERS
)

HEADERS += MODERN_HEADERS + COROUTINE_HEADERS
