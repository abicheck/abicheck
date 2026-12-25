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
    "AGGREGATE_INITIALIZATION_LOST": HeaderTrial(
        "Pair",
        "struct Pair { int a; int b; };",
        "struct Pair { int a; int b; Pair(); };",
        "int main(){Pair p{1, 1}; return p.a - p.b;}",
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
    "FUNC_BECAME_CONSTEVAL": HeaderTrial(
        "_Z4cubei",
        "constexpr int cube(int x){return x*x*x;}",
        "consteval int cube(int x){return x*x*x;}",
        "int main(int n, char **){return cube(n)-1;}",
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
    "PUBLIC_CONSTANT_FORM_CHANGED": HeaderTrial(
        "LIMIT",
        "#define LIMIT 4",
        "enum { LIMIT = 4 };",
        "#ifdef LIMIT\nint main(){}\n#else\nint main(){return 1;}\n#endif",
        new="1",
    ),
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
    "TEMPLATE_PARAM_LIST_CHANGED": HeaderTrial(
        "Both",
        "template<class T, class U> struct Both { T a; };",
        "template<class T> struct Both { T a; };",
        "int main(){return Both<int, long>{}.a;}",
    ),
    "TYPE_ACCESS_CHANGED": HeaderTrial(
        "Box::Item",
        "class Box { public: struct Item { int n; }; };",
        "class Box { private: struct Item { int n; }; };",
        "int main(){return Box::Item{}.n;}",
    ),
    "TYPE_ACCESS_WIDENED": HeaderTrial(
        "Box::Item",
        "class Box { private: struct Item { int n; }; };",
        "class Box { public: struct Item { int n; }; };",
        "int main(){return Box::Item{}.n;}",
        old="reject",
        new="0",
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
