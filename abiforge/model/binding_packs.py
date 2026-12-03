"""C++26 binding packs with independently selected lengths."""

from __future__ import annotations

from .structured_bindings import State


def header(state: State) -> str:
    first, second, form = state
    small, large = ("shorter", "longer") if form & 1 else ("small", "large")
    attr = " [[maybe_unused]]" if form & 2 else ""
    packs = (small, large)
    return (
        'extern "C" int anchor();\n'
        "namespace fixture {\n"
        "struct Pair { int a; int b; };\n"
        "struct Triple { int a; int b; int c; };\n"
        "inline auto compute(bool other) {\n"
        "    return [other]<class = void>() {\n"
        f"        auto [one, ...{small}{attr}] = Pair{{1, 2}};\n"
        f"        auto [...{large}{attr}, two] = Triple{{3, 4, 5}};\n"
        f"        return int(other ? 2 + sizeof...({packs[second]}) : sizeof...({packs[first]}));\n"
        "    }();\n"
        "}\n"
        "static_assert(__is_same(decltype(compute(false)), int));\n"
        "}\n"
    )


def middle_pack_control(*, index_empty: bool) -> str:
    selection = "empty...[0]" if index_empty else "values...[0] + sizeof...(empty)"
    return (
        "struct Pair { int a; int b; };\n"
        "struct Triple { int a; int b; int c; };\n"
        "template<class = void> constexpr int check() {\n"
        "    auto [left, ...empty, right] = Pair{1, 2};\n"
        "    auto [head, ...values, tail] = Triple{3, 4, 5};\n"
        f"    return {selection};\n"
        "}\n"
        "static_assert(check<>() == 4);\n"
    )
