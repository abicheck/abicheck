"""Top-level cv on deduced by-value explicit object parameters."""

from __future__ import annotations

CV = ("", "const", "volatile", "const volatile")
State = tuple[int, bool]


def header(state: State) -> str:
    cv, named = state
    qualifiers = CV[cv]
    template = "<class Self>" if named else ""
    parameter = f"Self {qualifiers}".strip() if named else f"{qualifiers} auto".strip()
    return _header(f"{template}(this {parameter} self, int)")


def forwarding_header() -> str:
    return _header("(this auto&& self, int)")


def _header(declarator: str) -> str:
    return (
        "namespace api {\n"
        "struct Receiver {};\n"
        "constexpr int receiver_cv(Receiver&) { return 0; }\n"
        "constexpr int receiver_cv(const Receiver&) { return 1; }\n"
        "constexpr int receiver_cv(volatile Receiver&) { return 2; }\n"
        "constexpr int receiver_cv(const volatile Receiver&) { return 3; }\n"
        f"using Callback = decltype([]{declarator} -> int {{\n"
        "    return receiver_cv(self);\n"
        "});\n"
        "}\n"
        "namespace unchanged { using Callback = decltype([](int n) { return n; }); }\n"
        'extern "C" int anchor();\n'
    )


CLIENT = """\
#include "api.hpp"
#include <cstdio>
#include <type_traits>
using api::Receiver;
template<class T> int observe(Receiver& receiver) {
    auto address = &api::Callback::operator()<T>;
    static_assert(std::is_same_v<decltype(address), int (*)(T, int)>);
    return address(receiver, 0);
}
int main() {
    Receiver receiver;
    std::printf("%d %d %d %d %d\\n", observe<Receiver>(receiver),
                observe<Receiver&>(receiver), observe<const Receiver&>(receiver),
                observe<volatile Receiver&>(receiver),
                observe<const volatile Receiver&>(receiver));
}
"""

DEPENDENT_RETURN_CONTROL = """\
#include <type_traits>
struct Receiver {};
using Unqualified = decltype([](this auto self, int)
    -> std::conditional_t<std::is_const_v<decltype(self)>, long, int> { return 0; });
using Qualified = decltype([](this const auto self, int)
    -> std::conditional_t<std::is_const_v<decltype(self)>, long, int> { return 0; });
static_assert(std::is_same_v<decltype(&Unqualified::operator()<Receiver>),
                             int (*)(Receiver, int)>);
static_assert(std::is_same_v<decltype(&Qualified::operator()<Receiver>),
                             long (*)(Receiver, int)>);
"""
