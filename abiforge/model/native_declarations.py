"""C++20 declaration edits with a frozen source client and link witness."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DeclarationEdit:
    before: str
    after: str
    definition: str
    client: str
    outcome: str
    kind: str
    verdict: str


_PREFIX = "".join(f"template<class T> struct S{i} {{T value;}};\n" for i in range(32))

EDITS = {
    "immediate": DeclarationEdit(
        "constexpr int eval(int x) { return x; }",
        "consteval int eval(int x) { return x; }",
        "",
        "int use(int n) { return eval(n); }",
        "compile",
        "FUNC_CONSTEVAL_ADDED",
        "API_BREAK",
    ),
    "immediate_member": DeclarationEdit(
        "struct Math { static constexpr int eval(int x) {return x;} };",
        "struct Math { static consteval int eval(int x) {return x;} };",
        "",
        "int use(int n) { return Math::eval(n); }",
        "compile",
        "FUNC_CONSTEVAL_ADDED",
        "API_BREAK",
    ),
    "immediate_template": DeclarationEdit(
        "template<class T> constexpr T eval(T x) {return x;}",
        "template<class U> consteval U eval(U x) {return x;}",
        "",
        "int use(int n) { return eval(n); }",
        "compile",
        "FUNC_CONSTEVAL_ADDED",
        "API_BREAK",
    ),
    "function_default": DeclarationEdit(
        "template<class T=int> T value() {return {};} ",
        "template<class U=long> U value() {return {};} ",
        "",
        "static_assert(__is_same(decltype(value()), int)); int use(int n) {return n;}",
        "compile",
        "TEMPLATE_PARAM_DEFAULT_CHANGED",
        "API_BREAK",
    ),
    "member_default": DeclarationEdit(
        "struct A {template<class T=int> static T f(){return {};} };",
        "struct A {template<class T=long> static T f(){return {};} };",
        "",
        "static_assert(__is_same(decltype(A::f()),int)); int use(int n){return n;}",
        "compile",
        "TEMPLATE_PARAM_DEFAULT_CHANGED",
        "API_BREAK",
    ),
    "alias_default": DeclarationEdit(
        "struct A {template<class T=int> using X=T;};",
        "struct A {template<class T=long> using X=T;};",
        "",
        "static_assert(__is_same(A::X<>,int)); int use(int n){return n;}",
        "compile",
        "TEMPLATE_PARAM_DEFAULT_CHANGED",
        "API_BREAK",
    ),
    "nested_default": DeclarationEdit(
        "template<class U> struct A {template<class T=int> struct X {T value;};};",
        "template<class U> struct A {template<class T=long> struct X {T value;};};",
        "",
        "static_assert(__is_same(decltype(A<char>::X<>::value),int)); int use(int n){return n;}",
        "compile",
        "TEMPLATE_PARAM_DEFAULT_CHANGED",
        "API_BREAK",
    ),
    "template_aggregate": DeclarationEdit(
        "template<class T> struct Pair {T a,b;};",
        "template<class T> struct Pair {Pair()=default; T a,b;};",
        "",
        "int use(int n){return Pair<int>{n,2}.a;}",
        "compile",
        "TYPE_AGGREGATE_LOST",
        "API_BREAK",
    ),
    "template_storage": DeclarationEdit(
        "template<class T> inline int slot=1;",
        "template<class T> inline thread_local int slot=1;",
        "",
        "constexpr int* p=&slot<int>; int use(int n){return n+*p;}",
        "compile",
        "VAR_THREAD_LOCAL_CHANGED",
        "BREAKING",
    ),
    "nttp_aggregate": DeclarationEdit(
        "template<int N> struct Pair {int a,b;};",
        "template<int N> struct Pair {Pair()=default; int a,b;};",
        "",
        "int use(int n){return Pair<2>{n,2}.a;}",
        "compile",
        "TYPE_AGGREGATE_LOST",
        "API_BREAK",
    ),
    "nttp_storage": DeclarationEdit(
        "template<int N> inline int slot=N;",
        "template<int N> inline thread_local int slot=N;",
        "",
        "constexpr int* p=&slot<2>; int use(int n){return n+*p;}",
        "compile",
        "VAR_THREAD_LOCAL_CHANGED",
        "BREAKING",
    ),
    "constrained_aggregate": DeclarationEdit(
        "template<class T> requires(sizeof(T)==1) struct Pair {T a,b;};",
        "template<class T> requires(sizeof(T)==1) struct Pair {Pair()=default; T a,b;};",
        "",
        "int use(int n){return Pair<char>{char(n),2}.a;}",
        "compile",
        "TYPE_AGGREGATE_LOST",
        "API_BREAK",
    ),
    "late_aggregate": DeclarationEdit(
        _PREFIX + "template<class T> struct Pair {T a,b;};",
        _PREFIX + "template<class T> struct Pair {Pair()=default; T a,b;};",
        "",
        "int use(int n){return Pair<int>{n,2}.a;}",
        "compile",
        "TYPE_AGGREGATE_LOST",
        "API_BREAK",
    ),
    "aggregate": DeclarationEdit(
        "struct Pair { int a,b; }; int consume(Pair);",
        "struct Pair { Pair()=default; int a,b; }; int consume(Pair);",
        "int consume(Pair p) {return p.a;}",
        "int use(int n) { return consume(Pair{n,1}); }",
        "compile",
        "TYPE_AGGREGATE_LOST",
        "API_BREAK",
    ),
    "designated": DeclarationEdit(
        "struct Pair { int a,b; }; int consume(Pair);",
        "struct Pair { Pair()=default; int a,b; }; int consume(Pair);",
        "int consume(Pair p) {return p.a;}",
        "int use(int n) { return consume(Pair{.a=n,.b=1}); }",
        "compile",
        "TYPE_AGGREGATE_LOST",
        "API_BREAK",
    ),
    "thread_storage": DeclarationEdit(
        "extern int slot;",
        "extern thread_local int slot;",
        "{storage}int slot=42;",
        "int use(int) {return slot;}",
        "link",
        "VAR_THREAD_LOCAL_CHANGED",
        "BREAKING",
    ),
    "weak": DeclarationEdit(
        "int soft();",
        "int soft() __attribute__((weak));",
        "int soft() {return 1;}",
        "int use(int) {return soft();}",
        "weak",
        "DECLARATION_WEAK_CHANGED",
        "COMPATIBLE_WITH_RISK",
    ),
    "function_label": DeclarationEdit(
        'int call() asm("entry_v1");',
        'int call() asm("entry_v2");',
        "int call(){return 1;}",
        "int use(int) {return call();}",
        "link",
        "DECLARATION_ASM_LABEL_CHANGED",
        "BREAKING",
    ),
    "variable_label": DeclarationEdit(
        'extern int value asm("data_v1");',
        'extern int value asm("data_v2");',
        "int value=1;",
        "int use(int) {return value;}",
        "link",
        "DECLARATION_ASM_LABEL_CHANGED",
        "BREAKING",
    ),
}
