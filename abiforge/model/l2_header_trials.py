# SPDX-License-Identifier: Apache-2.0
"""C++20 public declaration challenges beyond the ordinary EditOp domain.

Each program is compiled again against the installed header. These clients
establish source behaviour only. Nothing about them reaches the scanner.
"""

from __future__ import annotations

from dataclasses import dataclass

from abiforge.model import aggregate_designators


@dataclass(frozen=True)
class HeaderTrial:
    symbol: str
    before: str
    after: str
    client: str
    # An old call that stops compiling, a newly legal call, or a rebuilt
    # program whose result changes. "reject" is a compiler diagnostic.
    old: str = "0"
    new: str = "reject"


def _widen(client: str, subject: str) -> HeaderTrial:
    return HeaderTrial(
        subject,
        "class Box { private: int n; int f() {return n;} };",
        "class Box { public: int n; int f() {return n;} };",
        client,
        old="reject",
        new="0",
    )


def _designators() -> HeaderTrial:
    old = (False, False)
    new = (False, True)
    return HeaderTrial(
        "api::Packet",
        aggregate_designators.header(old),
        aggregate_designators.header(new),
        aggregate_designators.client(old, "list") + "int main() {}",
    )


# Source-only and backend-specific capabilities are measured explicitly.
# A diagnostic that needs source replay remains unconfirmed on B+H.
TRIALS = {
    "AGGREGATE_DESIGNATOR_ORDER_CHANGED": _designators(),
    "CLASS_TEMPLATE_SPECIALIZATION_CHANGED": HeaderTrial(
        "Rank<type-param-0 *>",
        "template<class T> struct Rank { enum { n = 0 }; }; template<class T> struct Rank<T *> { enum { n = 1 }; };",
        "template<class T> struct Rank { enum { n = 0 }; };",
        "int main(){return Rank<int *>::n - 1;}",
        new="255",
    ),
    "CONCEPT_ADDED": HeaderTrial(
        "Sized",
        "",
        "template<class T> concept Sized = sizeof(T)>2;",
        "template<class T> constexpr bool Sized = true; static_assert(Sized<int>); int main() {}",
    ),
    "FUNCTION_TEMPLATE_SPECIALIZATION_ADDED": HeaderTrial(
        "_Z4rankIiEiT_",
        "template<class T> int rank(T) { return 1; }",
        "template<class T> int rank(T) { return 1; } template<> inline int rank<int>(int) { return 2; }",
        "int main(){return rank(0) - 1;}",
        new="1",
    ),
    "INITIALIZER_LIST_CONSTRUCTOR_ADDED": HeaderTrial(
        "Bag::{ctor}",
        "#include <initializer_list>\ntemplate<class T> struct Bag { int n; Bag(T, T) : n(0) {} };",
        "#include <initializer_list>\ntemplate<class T> struct Bag { int n; Bag(T, T) : n(0) {} Bag(std::initializer_list<T>) : n(1) {} };",
        "int main(){return Bag<int>{1, 2}.n;}",
        new="1",
    ),
    "TEMPLATE_PARAMETER_LIST_CHANGED": HeaderTrial(
        "Pair",
        "template<class A, class B> struct Pair { int id; };",
        "template<class A> struct Pair { int id; };",
        "int main(){return Pair<int, int>{}.id;}",
    ),
    "CLASS_TEMPLATE_FRIEND_REMOVED": HeaderTrial(
        "Box",
        "template<class T> struct Reader; struct Box { private: int x; template<class> friend struct Reader; };",
        "template<class T> struct Reader; struct Box { private: int x; };",
        "template<class T> struct Reader { int read(Box b) {return b.x;} }; int main(){return Reader<int>{}.read(Box{});}",
    ),
    "CONCEPT_REMOVED": HeaderTrial(
        "Sized",
        "template<class T> concept Sized = sizeof(T)>2;",
        "",
        "static_assert(Sized<int>); int main() {}",
    ),
    "CONSTEXPR_VALUE_CHANGED": HeaderTrial(
        "limit",
        "inline constexpr int limit = 3;",
        "inline constexpr int limit = 4;",
        "static_assert(limit == 3); int main() {}",
    ),
    "CTOR_EXPLICIT_CONDITION_CHANGED": HeaderTrial(
        "Box::Box(type-param-0)",
        "template<class T> struct Box { explicit(sizeof(T)>4) Box(T) {} };",
        "template<class T> struct Box { explicit(sizeof(T)>2) Box(T) {} };",
        "int main(){ Box<int> b = 1; }",
    ),
    "DEDUCTION_GUIDE_SET_CHANGED": HeaderTrial(
        "Box",
        "template<class T> struct Box { T item; }; Box(int)->Box<int>;",
        "template<class T> struct Box { T item; }; Box(int)->Box<long>;",
        "int main(){static_assert(sizeof(Box{1}.item) == sizeof(int));}",
    ),
    "FIELD_ACCESS_WIDENED": _widen("int main(){return Box{}.n;}", "Box"),
    "FIELD_POINTEE_QUALIFIER_CHANGED": HeaderTrial(
        "Holder",
        "struct Holder { int *p; };",
        "struct Holder { const int *p; };",
        "int main(){int n = 1; Holder h{&n}; *h.p=0; return n;}",
    ),
    "FOREIGN_INCLUDE_REMOVED": HeaderTrial(
        "edit_seed.h",
        "#include <limits.h>\nint l2_limit();",
        "int l2_limit();",
        "int main(){return INT_MAX != 2147483647;}",
    ),
    "FUNC_BECAME_CONSTEVAL": HeaderTrial(
        "_Z4cubei",
        "constexpr int cube(int x){return x*x*x;}",
        "consteval int cube(int x){return x*x*x;}",
        "int main(int n, char**){return cube(n)-1;}",
    ),
    "FUNC_CONSTEXPR_REMOVED": HeaderTrial(
        "_Z4cubei",
        "inline constexpr int cube(int x){return x*x*x;}",
        "inline int cube(int x){return x*x*x;}",
        "static_assert(cube(3)==27); int main(){}",
    ),
    "INLINE_BODY_CHANGED": HeaderTrial(
        "foo",
        "inline int foo(int x){return x+1;}",
        "inline int foo(int x){return x+2;}",
        "int main(){return foo(2)-3;}",
        new="1",
    ),
    "METHOD_ACCESS_WIDENED": _widen("int main(){return Box{}.f();}", "_ZN3Box1fEv"),
    "PUBLIC_MACRO_REMOVED": HeaderTrial(
        "LIMIT", "#define LIMIT 4", "", "static_assert(LIMIT==4); int main(){}"
    ),
    "PUBLIC_MACRO_VALUE_CHANGED": HeaderTrial(
        "LIMIT",
        "#define LIMIT 4",
        "#define LIMIT 8",
        "static_assert(LIMIT==4); int main(){}",
    ),
    "PUBLIC_TYPEDEF_TARGET_CHANGED": HeaderTrial(
        "count_t",
        "using count_t = unsigned int;",
        "using count_t = long;",
        "static_assert(sizeof(count_t)==4); int main(){}",
    ),
    "STATIC_ASSERT_CHANGED": HeaderTrial(
        "Box",
        "template<class T> struct Box { static_assert(sizeof(T)>2); };",
        "template<class T> struct Box { static_assert(sizeof(T)>4); };",
        "int main(){ Box<int> b; }",
    ),
    "TEMPLATE_BODY_CHANGED": HeaderTrial(
        "plus",
        "template<class T> int plus(T x){return x+1;}",
        "template<class T> int plus(T x){return x+2;}",
        "int main(){return plus(2)-3;}",
        new="1",
    ),
    "UNINSTANTIATED_TEMPLATE_REMOVED": HeaderTrial(
        "plus",
        "template<class T> int plus(T x){return x+1;}",
        "",
        "int main(){return plus(2)-3;}",
    ),
    "VARIABLE_TEMPLATE_PATTERN_CHANGED": HeaderTrial(
        "width<int *>",
        "template<class T> inline constexpr int width = 1; static_assert(width<int*> > 0);",
        "template<class T> inline constexpr int width = 1; template<class T> inline constexpr int width<T*> = 2; static_assert(width<int*> > 0);",
        "static_assert(width<int*> == 1); int main(){}",
    ),
}
