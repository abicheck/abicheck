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
