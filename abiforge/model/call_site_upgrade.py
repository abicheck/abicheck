"""C++17 libraries and unchanged client expressions for call-site decisions."""

CALLS = {
    "virtual": {
        "base_default": "base.f()",
        "derived_default": "derived.f()",
        "base_explicit": "base.f(9)",
        "derived_explicit": "derived.f(9)",
    },
    "adl": {
        "unqualified_item": "pick(api::Item{})",
        "qualified_item": "::pick(api::Item{})",
        "unqualified_base": "pick(api::Base{})",
        "qualified_base": "::pick(api::Base{})",
    },
    "constructor": {"braces": "T{1, 2}.tag", "parens": "T(1, 2).tag"},
}


def library(family: str, updated: bool) -> tuple[str, str]:
    marker = 200 if updated else 100
    if family == "virtual":
        header = f"""
struct Base {{ virtual int f(int x = {7 if updated else 3}); }};
struct Derived : Base {{ int f(int x = 5) override; }};
Derived& instance();
"""
        body = f"""
int Base::f(int x) {{ return -({marker} + x); }}
int Derived::f(int x) {{ return {marker} + x; }}
Derived& instance() {{ static Derived obj; return obj; }}
"""
    elif family == "adl":
        friend = "friend int pick(const Item&);" if updated else ""
        header = f"""
namespace api {{ struct Base {{}}; struct Item : Base {{ {friend} }}; }}
int pick(const api::Base&);
"""
        body = f"int pick(const api::Base&) {{ return {marker + 1}; }}"
        if updated:
            body += f"\nnamespace api {{ int pick(const Item&) {{ return {marker + 2}; }} }}"
    elif family == "constructor":
        addition = "T(std::initializer_list<int>);" if updated else ""
        header = f"#include <initializer_list>\nstruct T {{ int tag; T(int,int); {addition} }};"
        body = f"T::T(int,int) : tag({marker + 1}) {{}}"
        if updated:
            body += f"\nT::T(std::initializer_list<int>) : tag({marker + 2}) {{}}"
    else:
        raise ValueError(family)
    return header, body


def client(family: str, forms: list[str]) -> str:
    setup = (
        "Derived& derived = instance(); Base& base = derived;"
        if family == "virtual"
        else ""
    )
    calls = "\n".join(f'std::printf("%d\\n", {CALLS[family][form]});' for form in forms)
    return f'#include "api.hpp"\n#include <cstdio>\nint main() {{ {setup}\n{calls}\n}}'
