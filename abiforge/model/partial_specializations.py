# SPDX-License-Identifier: Apache-2.0
"""Class-template patterns with a client that accesses the removed field."""

from dataclasses import dataclass

from .single_factor_edits import HeaderEdit


@dataclass(frozen=True)
class Pattern:
    name: str
    primary_params: str
    partial_params: str
    arguments: str
    concrete: str
    qualified: bool = False
    sibling: str = ""
    declarations: str = ""
    sibling_params: str = "class T"

    def header(self, *, has_field: bool) -> str:
        field = "int removed;" if has_field else ""
        specialization = (
            f"template<{self.partial_params}> struct "
            f"{'svs::' if self.qualified else ''}Node<{self.arguments}> "
            f"{{ int retained; {field} }};\n"
        )
        sibling = (
            f"template<{self.sibling_params}> struct Node<{self.sibling}> {{ int removed; }};"
            if self.sibling
            else ""
        )
        return (
            f"namespace svs {{ {self.declarations} "
            f"template<{self.primary_params}> struct Node {{ int removed; }}; "
            f"{sibling} }}\n"
            + (
                specialization
                if self.qualified
                else f"namespace svs {{ {specialization} }}"
            )
        )

    @property
    def client(self) -> str:
        return f"int use() {{ svs::Node<{self.concrete}> n; return n.removed; }}"

    def edit(self) -> HeaderEdit:
        return HeaderEdit(
            self.name,
            "simple-template-id",
            self.header(has_field=True),
            self.header(has_field=False),
            self.client,
        )


PATTERNS = (
    Pattern("partial-pointer", "class T", "class T", "T *", "int *"),
    Pattern("partial-reference", "class T", "class T", "T const &", "int const &"),
    Pattern(
        "partial-type-pack",
        "class... T",
        "class T, class... Tail",
        "T *, Tail...",
        "int *, double",
    ),
    Pattern("partial-integer", "class T, int Rank", "class T", "T *, 1", "int *, 1"),
    Pattern(
        "partial-forwarded-integer",
        "class T, int Count, bool Direct",
        "class T, int Extent",
        "T *, Extent, false",
        "int *, 3, false",
    ),
    Pattern(
        "partial-forwarded-integers",
        "long long Num, long long Den, int Count, bool Enabled",
        "long long Num, long long Den, int Count",
        "Num, Den, Count, false",
        "25, 11, 2, false",
    ),
    Pattern(
        "partial-forwarded-size-alias",
        "class T, Size Count",
        "Size Extent",
        "int, Extent",
        "int, 3",
        declarations="using Size = decltype(sizeof(0));",
    ),
    Pattern(
        "partial-array-bound",
        "class T",
        "class T, Size Extent",
        "const T[Extent]",
        "const char[3]",
        sibling="T[Extent]",
        declarations="using Size = decltype(sizeof(0));",
        sibling_params="class T, Size Extent",
    ),
    Pattern(
        "partial-constrained-type",
        "class T",
        "Callable T",
        "T",
        "svs::CallableClient",
        sibling="T",
        declarations=(
            "template<class T> concept Callable = requires { typename T::call_tag; }; "
            "template<class T> concept Sized = requires { typename T::size_tag; }; "
            "struct CallableClient { using call_tag = void; }; "
            "struct SizedClient { using size_tag = void; };"
        ),
        sibling_params="Sized T",
    ),
    Pattern(
        "partial-concept-type-pack",
        "class T",
        "Accepts<int> T",
        "T",
        "svs::IntClient",
        sibling="T",
        declarations=(
            "template<class T, class... Args> concept Accepts = "
            "requires { typename T::template argument<Args...>; }; "
            "struct IntClient { template<class Arg> requires __is_same(Arg, int) "
            "using argument = void; }; "
            "struct CharClient { template<class Arg> requires __is_same(Arg, char) "
            "using argument = void; };"
        ),
        sibling_params="Accepts<char> T",
    ),
    Pattern(
        "partial-qualified-integer",
        "class T, int Rank",
        "class T",
        "T *, 1",
        "int *, 1",
        qualified=True,
    ),
    Pattern(
        "partial-bool-false",
        "class T, bool Enabled",
        "class T",
        "T *, false",
        "int *, false",
        sibling="T *, true",
    ),
    Pattern(
        "partial-qualified-bool-true",
        "class T, bool Enabled",
        "class T",
        "T *, true",
        "int *, true",
        qualified=True,
        sibling="T *, false",
    ),
)
