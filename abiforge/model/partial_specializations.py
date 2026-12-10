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
    requirement: str = ""
    sibling_requirement: str = ""
    includes: tuple[str, ...] = ()
    deprecated: str = ""
    macro: bool = False

    def header(self, *, has_field: bool) -> str:
        field = "int removed;" if has_field else ""
        requirement = f"requires {self.requirement} " if self.requirement else ""
        sibling_requirement = (
            f"requires {self.sibling_requirement} " if self.sibling_requirement else ""
        )
        documentation = "/// A constrained specialization.\n" if requirement else ""
        attribute = f'[[deprecated("{self.deprecated}")]] ' if self.deprecated else ""
        specialization = (
            f"{documentation}template<{self.partial_params}> {requirement}struct {attribute}"
            f"{'svs::' if self.qualified else ''}Node<{self.arguments}> "
            f"{{ int retained; {field} }};\n"
        )
        if self.macro:
            specialization = (
                f"\n#define ABIFORGE_PATTERN {specialization.rstrip()}\n"
                "ABIFORGE_PATTERN\n#undef ABIFORGE_PATTERN\n"
            )
        sibling = (
            f"template<{self.sibling_params}> {sibling_requirement}struct Node<{self.sibling}> {{ int removed; }};"
            if self.sibling
            else ""
        )
        return (
            "".join(f"#include <{header}>\n" for header in self.includes)
            + f"namespace svs {{ {self.declarations} "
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
    Pattern(
        "partial-macro-enable-if",
        "class T, class = void",
        "class T",
        "Box<T>, std::enable_if_t<std::is_same_v<T, int>>",
        "svs::Box<int>",
        declarations="template<class> struct Box {};",
        sibling="Box<T>, std::enable_if_t<std::is_same_v<T, char>>",
        includes=("type_traits",),
        macro=True,
    ),
    Pattern(
        "partial-nested-deduced-pointer",
        "class T",
        "auto *Function",
        "FunctionTag<Function>",
        "svs::FunctionTag<&svs::kernel>",
        declarations=(
            "inline int kernel(int n) { return n; }\n"
            "template<auto *Function> struct FunctionTag {};\n"
            "template<auto Value> struct ValueTag {};"
        ),
        sibling_params="auto Value",
        sibling="ValueTag<Value>",
    ),
    Pattern(
        "partial-nested-record-default",
        "class T",
        "class T, int N",
        "Box<T, N>",
        "svs::Box<int, 2>",
        declarations=(
            "template<class...> struct Properties {};\n"
            "template<class T, int N, class P = Properties<>> struct Box {};"
        ),
        sibling_params="class T, int N",
        sibling="Box<T, N, Properties<void>>",
    ),
    Pattern(
        "partial-nested-fixed-enum",
        "class T",
        "class T, int N",
        "Box<T, N, Kind::image>",
        "svs::Box<int, 2, svs::Kind::image>",
        declarations=(
            "enum class Kind { image = 2017, device = 2014 };\n"
            "template<class T, int N, Kind K> struct Box {};"
        ),
        sibling_params="class T, int N",
        sibling="Box<T, N, Kind::device>",
    ),
    Pattern(
        "partial-applied-template-binder",
        "class T",
        "template<class> class Wrap",
        "Wrap<void>",
        "svs::Holder<void>",
        declarations="template<class> struct Holder {};",
        sibling_params="template<class> class Wrap",
        sibling="Wrap<int>",
    ),
    Pattern(
        "partial-applied-template-scalar-binder",
        "class T",
        "template<class> class Wrap, int N",
        "Wrap<std::integral_constant<int, N>>",
        "svs::Holder<std::integral_constant<int, 3>>",
        declarations="template<class> struct Holder {};",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-applied-variadic-template-binder",
        "class A, class B",
        "template<auto...> class Wrap, auto... A, auto... B",
        "Wrap<A...>, Wrap<B...>",
        "svs::Options<1>, svs::Options<2, 3>",
        declarations="template<auto...> struct Options {};",
    ),
    Pattern(
        "partial-forwarded-binary-template",
        "class Data, template<class, class> class Flatten, class... Args",
        "class Data, template<class, class> class Flatten, class First, class... Rest",
        "Data, Flatten, First, Rest...",
        "int, svs::Pair, char, double",
        declarations="template<class A, class B> struct Pair {};",
    ),
    Pattern(
        "partial-forwarded-variadic-value-template",
        "class Tag, template<auto...> class Property, auto... Args",
        "template<auto...> class Property, auto... Args",
        "void, Property, Args...",
        "void, svs::Values, 1, true",
        declarations="template<auto...> struct Values {};",
    ),
    Pattern(
        "partial-scalar-pack-prefix",
        "unsigned... Values",
        "unsigned First, unsigned... Rest",
        "First, Rest...",
        "1, 2, 3",
    ),
    Pattern(
        "partial-enum-pack-prefix",
        "Mode... Values",
        "Mode First, Mode... Rest",
        "First, Rest...",
        "svs::Mode::first, svs::Mode::second",
        declarations="enum class Mode { first, second };",
    ),
    Pattern(
        "partial-mixed-character-packs",
        "class A, class B, char... Extra",
        "unsigned... Rest, char... Parsed, char... Tail",
        "Values<0, Rest...>, Tags<Parsed...>, Tail...",
        "svs::Values<0, 1>, svs::Tags<'a'>, 'b'",
        declarations="template<unsigned...> struct Values {}; template<char...> struct Tags {};",
        sibling_params="unsigned... Rest, char... Parsed, char... Tail",
        sibling="Values<1, Rest...>, Tags<Parsed...>, Tail...",
    ),
    Pattern(
        "partial-ext-vector-direct-bound",
        "class T, int Key",
        "class T, int N",
        "T __attribute__((ext_vector_type(N))), 0",
        "svs::Lane<int, 4>, 0",
        declarations="template<class T, int N> using Lane = T __attribute__((ext_vector_type(N)));",
        sibling_params="class T, int N",
        sibling="T __attribute__((ext_vector_type(N))), 1",
    ),
    Pattern(
        "partial-ext-vector-alias-bound",
        "class T, int Key",
        "class T, int N",
        "Lane<T, N>, 0",
        "svs::Lane<int, 4>, 0",
        declarations="template<class T, int N> using Lane = T __attribute__((ext_vector_type(N)));",
        sibling_params="class T, int N",
        sibling="Lane<T, N>, 1",
    ),
    Pattern(
        "partial-type-pack-wrapped-values",
        "class Key, class... Values",
        "unsigned First, unsigned... Rest",
        "int, std::integral_constant<unsigned, First>, std::integral_constant<unsigned, Rest>...",
        "int, std::integral_constant<unsigned, 1>, std::integral_constant<unsigned, 2>",
        sibling_params="unsigned First, unsigned... Rest",
        sibling="char, std::integral_constant<unsigned, First>, std::integral_constant<unsigned, Rest>...",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-type-pack-wrapped-enums",
        "class Key, class... Values",
        "Mode M, Scope S",
        "int, std::integral_constant<Mode, M>, std::integral_constant<Scope, S>",
        "int, std::integral_constant<svs::Mode, svs::Mode::first>, std::integral_constant<svs::Scope, svs::Scope::local>",
        declarations="enum class Mode { first }; enum class Scope { local };",
        sibling_params="Mode M, Scope S",
        sibling="char, std::integral_constant<Mode, M>, std::integral_constant<Scope, S>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-macro-bound-scalar",
        "class T",
        "class Tag, int Count",
        "Box<Tag, Count>",
        "svs::Box<int, 3>",
        declarations="template<class T, int Size, class = void> struct Box {};",
        sibling_params="class Tag, int Count",
        sibling="Box<const Tag, Count>",
        macro=True,
    ),
    Pattern(
        "partial-macro-bound-enum",
        "class T",
        "Mode Choice",
        "Box<Choice>",
        "svs::Box<svs::Mode::first>",
        declarations=(
            "enum class Mode { first, second }; template<Mode Value> struct Box {};"
        ),
        macro=True,
    ),
    Pattern(
        "partial-concrete-template-argument",
        "template<class> class Family, class T",
        "class T",
        "left::Box, T",
        "svs::left::Box, int",
        declarations=(
            "namespace left { template<class> struct Box {}; } "
            "namespace right { template<class> struct Box {}; } "
        ),
        sibling="right::Box, T",
    ),
    Pattern(
        "partial-forwarded-scalar-template-template",
        "int N, template<int> class T",
        "template<int> class T",
        "1, T",
        "1, svs::Wrap",
        declarations="template<int> struct Wrap {}; ",
        sibling_params="template<int> class T",
        sibling="2, T",
    ),
    Pattern(
        "partial-forwarded-template-template-pack",
        "class T, class Guard, template<class> class... Checks",
        "class T, template<class> class... Checks",
        "T, Void<Checks<T>...>, Checks...",
        "int, void, svs::Valid, svs::Applicable",
        declarations=(
            "template<class...> struct VoidImpl { using type = void; }; "
            "template<class... T> using Void = typename VoidImpl<T...>::type; "
            "template<class> struct Valid {}; "
            "template<class> struct Applicable {}; "
        ),
        sibling_params="class T, template<class> class... Checks",
        sibling="T, char, Checks...",
    ),
    Pattern(
        "partial-forwarded-enum-parameter",
        "Mode Position, class T",
        "Mode Position, class T",
        "Position, T *",
        "svs::Mode::local, int *",
        declarations="enum class Mode { indexed, local }; ",
        sibling_params="Mode Position, class T",
        sibling="Position, const T *",
    ),
    Pattern(
        "partial-deprecated-enum-parameter",
        "Mode Position, class T",
        "Mode Position, class T",
        "Position, Buffer<T>",
        "svs::Mode::local, svs::Buffer<int>",
        declarations=(
            "enum class Mode { indexed, local }; "
            "template<class T, int Rank = 1, class Storage = void> struct Buffer {}; "
        ),
        sibling_params="Mode Position, class T",
        sibling="Position, Buffer<T, 2>",
        deprecated="use pointers",
    ),
    Pattern(
        "partial-nested-enum-parameter",
        "class T, class Range",
        "class T, class U, Mode Position",
        "T, Set<U, Position>",
        "int, svs::Set<char, svs::Mode::local>",
        declarations=(
            "enum class Mode { indexed, local }; "
            "template<class T, Mode Position> struct Set {}; "
            "template<class T, Mode Position> struct OtherSet {}; "
        ),
        sibling_params="class T, class U, Mode Position",
        sibling="T, OtherSet<U, Position>",
    ),
    Pattern(
        "partial-direct-integer-pack",
        "int N, int... Items",
        "int... Items",
        "0, Items...",
        "0, 7, 9",
        sibling_params="int... Items",
        sibling="1, Items...",
    ),
    Pattern(
        "partial-forwarded-template-template",
        "template<class> class Port, class T",
        "template<class> class Port, class... Items",
        "Port, Tuple<Items...>",
        "svs::Wrapper, svs::Tuple<int>",
        declarations=(
            "template<class...> struct Tuple {}; "
            "template<class...> struct OtherTuple {}; "
            "template<class> struct Wrapper {}; "
        ),
        sibling_params="template<class> class Port, class... Items",
        sibling="Port, OtherTuple<Items...>",
    ),
    Pattern(
        "partial-nested-index-pack",
        "class T",
        "std::size_t... Slots",
        "std::index_sequence<Slots...>",
        "std::index_sequence<2, 4>",
        includes=("cstddef", "utility"),
    ),
    Pattern(
        "partial-void-t-member-call",
        "class T, class Enable = void",
        "class T",
        "T, std::void_t<decltype(std::declval<T>().size())>",
        "svs::Client",
        declarations="struct Client { int size() const { return 1; } };",
        includes=("utility",),
    ),
    Pattern(
        "partial-void-t-subscript",
        "class T, class Enable = void",
        "class T",
        "T, std::void_t<decltype(std::declval<T>().operator[](0))>",
        "svs::Client",
        declarations="struct Client { int operator[](int) const { return 1; } };",
        includes=("utility",),
    ),
    Pattern(
        "partial-void-t-call-operator-address",
        "class T, class Enable = void",
        "class T",
        "T, ::std::void_t<decltype(&T::operator())>",
        "svs::Client",
        declarations="struct Client { int operator()() const { return 1; } };",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-qualified-nested-type-pack",
        "class T",
        "class... Items",
        "left::Tuple<Items...>",
        "svs::left::Tuple<int, double>",
        sibling="right::Tuple<Items...>",
        sibling_params="class... Items",
        declarations=(
            "namespace left { template<class...> struct Tuple {}; } "
            "namespace right { template<class...> struct Tuple {}; }"
        ),
    ),
    Pattern(
        "partial-void-t-member",
        "class T, class Enable = void",
        "class T",
        "T, std::void_t<typename Traits<T>::member>",
        "svs::Client",
        sibling="T, int",
        declarations=(
            "template<class T> struct Traits { using member = typename T::tag; }; "
            "struct Client { using tag = int; };"
        ),
        includes=("type_traits",),
    ),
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
            "\n/// A type with a call tag.\n"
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
        "partial-associated-concept-pack",
        "class From, class To",
        "class To, class... Items",
        "const Series<Items...>&, To",
        "const svs::Series<float>&, int",
        sibling="const Series<Items...>&, To",
        sibling_params="class To, class... Items",
        requirement="Ready<tags::Value, To, Items...>",
        sibling_requirement="Ready<tags::Reference, To, Items...>",
        declarations=(
            "namespace tags { struct Value {}; struct Reference {}; } "
            "template<class... Ts> struct Series {}; "
            "template<class Tag, class To, class... Ts> concept Ready = "
            "(__is_same(Tag, tags::Value) && __is_same(To, int)) || "
            "(__is_same(Tag, tags::Reference) && __is_same(To, char));"
        ),
    ),
    Pattern(
        "partial-variable-template-requires",
        "class From, class To",
        "class To, class... Items",
        "const Series<Items...>&, To",
        "const svs::Series<float>&, int",
        sibling="const Series<Items...>&, To",
        sibling_params="class To, class... Items",
        requirement="tags::applicable<tags::Value, To, Items...>",
        sibling_requirement="tags::applicable<tags::Reference, To, Items...>",
        declarations=(
            "template<class... Ts> struct Series {}; "
            "namespace tags { enum Category { Value = 2, Reference = 3 }; "
            "template<Category Tag, class To, class... Ts> inline constexpr bool applicable = "
            "(Tag == Value && __is_same(To, int)) || (Tag == Reference && __is_same(To, char)); }"
        ),
    ),
    Pattern(
        "partial-overloaded-predicate-requires",
        "class T",
        "class T",
        "T",
        "int",
        sibling="T",
        requirement="(tags::ready<T>())",
        sibling_requirement="(tags::alternate<T>())",
        declarations=(
            "namespace tags { template<class T> constexpr bool ready() { return false; } "
            "template<class T> requires __is_same(T, int) "
            "constexpr bool ready() { return true; } "
            "template<class T> constexpr bool alternate() { return __is_same(T, char); } }"
        ),
    ),
    Pattern(
        "partial-nested-permuted-values",
        "class T, int Key",
        "int A, int B",
        "Cell<B, A>, A",
        "svs::Cell<5, 3>, 3",
        sibling="Cell<A, B>, A",
        sibling_params="int A, int B",
        declarations="template<int Left, int Right> struct Cell {};",
    ),
    Pattern(
        "partial-nested-size-alias",
        "class T",
        "class T, Size Extent",
        "Wrapper<Buffer<T, Extent>>",
        "svs::Wrapper<svs::Buffer<int, 3>>",
        declarations=(
            "using Size = decltype(sizeof(0)); "
            "template<class T, Size Count> struct Buffer {}; "
            "template<class T> struct Wrapper {};"
        ),
    ),
    Pattern(
        "partial-enum-value",
        "flags::Choice Which, class T",
        "class T",
        "flags::First, T",
        "svs::flags::First, int",
        sibling="flags::Second, T",
        declarations="namespace flags { enum Choice { First = 1, Second = 2 }; }",
    ),
    Pattern(
        "partial-nested-auto-value",
        "class T",
        "auto V",
        "Const<V>",
        "svs::Const<3>",
        declarations="template<auto Entry> struct Const {};",
    ),
    Pattern(
        "partial-member-scalar-alias",
        "class T",
        "unsigned Size",
        "Key::Value<Size>",
        "svs::Key::Value<3>",
        declarations=(
            "template<class Owner, class Value> struct Box {}; "
            "struct Key { template<unsigned N> using Value = "
            "Box<Key, std::integral_constant<unsigned, N>>; }; "
            "struct Other { template<unsigned N> using Value = "
            "Box<Other, std::integral_constant<unsigned, N>>; }; "
        ),
        sibling_params="unsigned Size",
        sibling="Other::Value<Size>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-member-scalar-alias-ancestor-qualification",
        "class T",
        "Level Size",
        "backend::Key::Value<Size>",
        "svs::backend::Key::Value<svs::Level::three>",
        declarations=(
            "enum class Level : unsigned { three = 3 }; "
            "namespace traits { template<class Owner, class Value> struct Box {}; } "
            "namespace backend { "
            "struct Key { template<Level N> using Value = "
            "traits::Box<Key, std::integral_constant<Level, N>>; }; "
            "struct Other { template<Level N> using Value = "
            "traits::Box<Other, std::integral_constant<Level, N>>; }; "
            "} "
        ),
        sibling_params="Level Size",
        sibling="backend::Other::Value<Size>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-member-scalar-alias-pack",
        "class T",
        "unsigned First, unsigned... Rest",
        "Key::Value<First, Rest...>",
        "svs::Key::Value<3, 4, 5>",
        declarations=(
            "template<class Owner, class... Values> struct Box {}; "
            "struct Key { template<unsigned N, unsigned... R> using Value = "
            "Box<Key, std::integral_constant<unsigned, N>, "
            "std::integral_constant<unsigned, R>...>; }; "
            "struct Other { template<unsigned N, unsigned... R> using Value = "
            "Box<Other, std::integral_constant<unsigned, N>, "
            "std::integral_constant<unsigned, R>...>; }; "
        ),
        sibling_params="unsigned First, unsigned... Rest",
        sibling="Other::Value<First, Rest...>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-member-scalar-alias-pack-prefix",
        "class T",
        "unsigned First, unsigned... Rest",
        "Key::Value<First, Rest...>",
        "svs::Key::Value<3, 4, 5>",
        declarations=(
            "template<class Owner, class... Values> struct Box {}; "
            "struct Key { template<unsigned... N> using Value = "
            "Box<Key, std::integral_constant<unsigned, N>...>; }; "
            "struct Other { template<unsigned... N> using Value = "
            "Box<Other, std::integral_constant<unsigned, N>...>; }; "
        ),
        sibling_params="unsigned First, unsigned... Rest",
        sibling="Other::Value<First, Rest...>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-member-scalar-alias-type-argument",
        "class T",
        "Level Size, class Hint",
        "Key::Value<Size, Hint>",
        "svs::Key::Value<svs::Level::three, void>",
        declarations=(
            "enum class Level : unsigned { three = 3 }; "
            "template<class Owner, class Value, class Tag> struct Box {}; "
            "struct Key { template<Level N, class U> using Value = "
            "Box<Key, std::integral_constant<Level, N>, U>; }; "
            "struct Other { template<Level N, class U> using Value = "
            "Box<Other, std::integral_constant<Level, N>, U>; }; "
        ),
        sibling_params="Level Size, class Hint",
        sibling="Other::Value<Size, Hint>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-member-scalar-alias-permuted",
        "class T",
        "unsigned First, unsigned Second",
        "Key::Value<First, Second>",
        "svs::Key::Value<3, 4>",
        declarations=(
            "template<class Owner, class... Values> struct Box {}; "
            "struct Key { template<unsigned A, unsigned B> using Value = "
            "Box<Key, std::integral_constant<unsigned, B>, "
            "std::integral_constant<unsigned, A>>; }; "
            "struct Other { template<unsigned A, unsigned B> using Value = "
            "Box<Other, std::integral_constant<unsigned, B>, "
            "std::integral_constant<unsigned, A>>; }; "
        ),
        sibling_params="unsigned First, unsigned Second",
        sibling="Other::Value<First, Second>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-nested-trailing-type-default",
        "class T",
        "class T, int Count",
        "Box<T, Count>",
        "svs::Box<int, 3>",
        declarations="template<class T, int Length, class Tag = void> struct Box {};",
        sibling_params="class T, int Count",
        sibling="Box<T, Count, char>",
    ),
    Pattern(
        "partial-enable-if-nested-trait-member",
        "class T, class = void",
        "class T, int Size",
        "Tile<T, Size>, typename std::enable_if_t<Ready<Tile<T, Size>, T>::value>",
        "svs::Tile<int, 3>",
        declarations=(
            "template<class T, int Size> struct Tile {}; "
            "template<class Tile, class T> struct Ready : std::true_type {}; "
        ),
        includes=("type_traits",),
    ),
    Pattern(
        "partial-enable-if-converted-scalar",
        "class T, class = void",
        "class T, int Size",
        "Tile<T, Size>, std::enable_if_t<Ready<Tile<T, Size>, T>::value>",
        "svs::Tile<int, 3>",
        declarations=(
            "template<class T, unsigned Size> struct Tile {}; "
            "template<class Tile, class T> struct Ready : std::true_type {}; "
        ),
        includes=("type_traits",),
    ),
    Pattern(
        "partial-enable-if-conjunction",
        "class T, int Size, class = void",
        "class T, int Size",
        "T, Size, typename std::enable_if<(\n"
        "    !std::is_same_v<T, void> && Size != 0)>::type",
        "int, 3",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-enable-if-boolean-literals",
        "class T, int Size, bool View, class = void",
        "class T, int Size, bool View",
        "T, Size, View, std::enable_if_t<Size == 3 && View == false && "
        "!detail::Known<T>::value>",
        "int, 3, false",
        declarations="namespace detail { template<class T> struct Known : std::false_type {}; } ",
        sibling_params="class T, int Size, bool View",
        sibling="T, Size, View, std::enable_if_t<Size == 3 && View == true>",
        includes=("type_traits",),
    ),
    Pattern(
        "partial-nested-value-default",
        "class T, class Tag = void",
        "class T, int Count",
        "Box<T, Count>",
        "svs::Box<int, 3>",
        declarations="template<class T, int Length> struct Box {};",
    ),
    Pattern(
        "partial-bitint-width",
        "class T, class Tag",
        "int Count, class Tag",
        "detail::Signed<Count>, Tag",
        "svs::detail::Signed<9>, void",
        sibling="detail::Unsigned<Count>, Tag",
        sibling_params="int Count, class Tag",
        declarations=(
            "\n#pragma clang diagnostic push\n"
            '#pragma clang diagnostic ignored "-Wbit-int-extension"\n'
            "namespace detail { template<int Size> using Signed = _BitInt(Size); "
            "template<int Size> using Unsigned = unsigned _BitInt(Size); }\n"
            "#pragma clang diagnostic pop\n"
        ),
    ),
    Pattern(
        "partial-structural-value",
        "class T",
        "class C, unsigned N, detail::Fixed<C, N> Key",
        "detail::Box<C, N, Key, void>",
        'svs::detail::Box<char, 2, "a", void>',
        sibling="detail::Box<C, N, Key, int>",
        sibling_params="class C, unsigned N, detail::Fixed<C, N> Key",
        declarations=(
            "namespace detail { template<class Char, unsigned Len> struct Fixed { "
            "Char data[Len]; constexpr Fixed(const Char (&s)[Len]) : data{} { "
            "for (unsigned i = 0; i < Len; ++i) data[i] = s[i]; } }; "
            "template<class Char, unsigned Len, Fixed<Char, Len> Val, class Tag> "
            "struct Box {}; }"
        ),
    ),
    Pattern(
        "partial-unsigned-max",
        "class T, unsigned long N",
        "class T",
        "T, Max",
        "int, static_cast<unsigned long>(-1)",
        declarations="inline constexpr unsigned long Max = static_cast<unsigned long>(-1);",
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


def void_t_predicate_edit() -> HeaderEdit:
    """Change which input type satisfies a dependent member predicate."""
    header = """#include <type_traits>
template<class T, class = void> struct Category : std::false_type {};
template<class T> struct Category<T, std::void_t<typename T::category>> : std::true_type {};
struct Iterator { using category = int; };
struct Both { using category = int; using concept_tag = int; };
"""
    return HeaderEdit(
        "partial-void-t-predicate",
        "dependent-member-type",
        header,
        header.replace("typename T::category", "typename T::concept_tag"),
        "static_assert(Category<Iterator>::value);",
        since=2017,
    )


def void_t_comparison_edit() -> HeaderEdit:
    """Require a different operator in a dependent two-operand expression."""
    header = """#include <type_traits>
#include <utility>
template<class T, class U, class = void> struct Probe : std::false_type {};
template<class T, class U>
struct Probe<T, U, std::void_t<decltype(std::declval<T>() == std::declval<U>())>> : std::true_type {};
struct EqualityOnly {};
inline bool operator==(const EqualityOnly&, const EqualityOnly&) { return true; }
"""
    return HeaderEdit(
        "partial-void-t-comparison",
        "dependent-comparison-expression",
        header,
        header.replace(">() == ", ">() != "),
        "static_assert(Probe<EqualityOnly, EqualityOnly>::value);",
        since=2017,
        through=2017,
    )


def dependent_layout_growth_edit() -> HeaderEdit:
    """Append storage to the pattern selected by a frozen client."""
    before = """template<int N, int... Values> struct Sequence {};
template<int... Values>
struct Sequence<0, Values...> { int existing; };
template<int... Values>
struct Sequence<1, Values...> { int existing; };
"""
    return HeaderEdit(
        "partial-dependent-layout-growth",
        "direct-integral-pack",
        before,
        before.replace(
            "Sequence<0, Values...> { int existing; }",
            "Sequence<0, Values...> { int existing; int added; }",
        ),
        "static_assert(sizeof(Sequence<0, 3, 5>) == sizeof(int));",
        since=2017,
    )


def anonymous_union_split_edit() -> HeaderEdit:
    """Split one injected union while keeping the same visible field names."""
    before = """template<class T, int N> struct Storage;
template<class T> struct Storage<T, 0> {
    T tag;
    union { T first; T second; };
};
template<class T> struct Storage<T, 1> {
    T tag;
    union { T first; T second; };
};
"""
    return HeaderEdit(
        "partial-anonymous-union-split",
        "anonymous-union-membership",
        before,
        before.replace(
            "union { T first; T second; };",
            "union { T first; }; union { T second; };",
            1,
        ),
        "static_assert(sizeof(Storage<int, 0>) == 2 * sizeof(int));",
        since=2017,
    )


def nested_anonymous_aggregate_edit() -> HeaderEdit:
    before = """__extension__ struct Storage {
    union {
        struct { char first[2]; char second[2]; char third[2]; };
        char bytes[8];
    };
};
"""
    return HeaderEdit(
        "nested-anonymous-aggregate",
        "anonymous-union-membership",
        before,
        before.replace(
            "char first[2]; char second[2]; char third[2];",
            "struct { char first[2]; }; struct { char second[2]; char third[2]; };",
        ),
        "constexpr Storage value = {{{{'a'}, {'b'}, {'c'}}}};\n"
        "static_assert(value.third[0] == 'c');",
        since=2017,
    )


def enable_if_binding_edits() -> tuple[HeaderEdit, HeaderEdit]:
    """Rename local type binders in a variable and a member predicate."""
    variable = """#include <type_traits>
namespace traits { template<class T> constexpr bool integral = std::is_integral_v<T>; }
template<class T, class = void> struct Node : std::false_type {};
template<class Input> struct Node<Input, std::enable_if_t<traits::integral<Input>>> : std::true_type {};
"""
    member = """#include <type_traits>
struct Ready { static constexpr bool flag = true; };
template<class T, class = void> struct Node {};
template<class Input> struct Node<Input, std::enable_if_t<Input::flag>> { int field; };
"""
    return (
        HeaderEdit(
            "partial-enable-if-variable-binding",
            "dependent-variable-template-predicate",
            variable,
            variable.replace("Input", "Argument").replace(
                "std::enable_if_t<traits::integral<Argument>>",
                "typename ::std::enable_if<traits::integral<Argument>>::type",
            ),
            "static_assert(Node<int>::value && !Node<double>::value);",
            compatible=True,
            since=2017,
        ),
        HeaderEdit(
            "partial-enable-if-member-binding",
            "dependent-member-predicate",
            member,
            member.replace("Input", "Argument").replace(" int field;", ""),
            "int use() { return Node<Ready>{}.field; }",
            since=2017,
        ),
    )
