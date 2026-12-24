"""C++ lookup fixtures for pointer-valued data-member callbacks."""

from __future__ import annotations

from enum import Enum

#: The findings about a declaration that only brings a name into a scope.
LOOKUP_KINDS = {"NAMESPACE_ALIAS_CHANGED", "USING_DECLARATION_REMOVED"}


class CallbackLookup(Enum):
    QUALIFIED = "qualified"
    NAMESPACE_ALIAS = "namespace-alias"
    USING_DECLARATION = "using-declaration"
    CHAINED_IMPORT = "chained-import"
    USING_DIRECTIVE = "using-directive"
    DIRECTIVE_ALIAS = "directive-alias"
    MULTIPLE_DIRECTIVES = "multiple-directives"
    TRANSITIVE_DIRECTIVE = "transitive-directive"
    MULTIPLE_TRANSITIVE_DIRECTIVES = "multiple-transitive-directives"
    RANKED_DIRECTIVES = "ranked-directives"
    RANKED_LEXICAL = "ranked-lexical"
    RANKED_TRANSITIVE = "ranked-transitive"
    QUALIFIED_DIRECTIVE = "qualified-directive"
    QUALIFIED_TRANSITIVE = "qualified-transitive"
    QUALIFIED_SHADOW = "qualified-shadow"
    CLASS_USING_ALIAS = "class-using-alias"
    CLASS_TYPEDEF = "class-typedef"
    NESTED_CLASS_ALIAS = "nested-class-alias"
    INHERITED_CLASS_ALIAS = "inherited-class-alias"
    TRANSITIVE_CLASS_ALIAS = "transitive-class-alias"
    BASE_USING_ALIAS = "base-using-alias"
    MULTIPLE_CLASS_BASES = "multiple-class-bases"
    NONVIRTUAL_CLASS_DIAMOND = "nonvirtual-class-diamond"
    VIRTUAL_CLASS_DIAMOND = "virtual-class-diamond"
    VIRTUAL_BASE_DOMINANCE = "virtual-base-dominance"
    INDIRECT_VIRTUAL_BASE_DOMINANCE = "indirect-virtual-base-dominance"
    CONTAINED_VIRTUAL_BASE_DOMINANCE = "contained-virtual-base-dominance"
    ALIASED_CLASS_BASE = "aliased-class-base"
    CHAINED_CLASS_BASE_ALIAS = "chained-class-base-alias"
    ALIASED_VIRTUAL_DOMINANCE = "aliased-virtual-dominance"
    CLASS_ALIAS_QUALIFIER = "class-alias-qualifier"
    CHAINED_CLASS_ALIAS_QUALIFIER = "chained-class-alias-qualifier"
    INHERITED_CLASS_ALIAS_QUALIFIER = "inherited-class-alias-qualifier"
    ALIAS_TEMPLATE_QUALIFIER = "alias-template-qualifier"
    CHAINED_ALIAS_TEMPLATE_QUALIFIER = "chained-alias-template-qualifier"
    SPECIALIZED_ALIAS_TEMPLATE_QUALIFIER = "specialized-alias-template-qualifier"
    CLASS_SPECIALIZATION_QUALIFIER = "class-specialization-qualifier"
    FORWARD_SPECIALIZATION_QUALIFIER = "forward-specialization-qualifier"
    ALIASED_SPECIALIZATION_QUALIFIER = "aliased-specialization-qualifier"
    INHERITED_SPECIALIZATION_MEMBER = "inherited-specialization-member"
    IMPORTED_SPECIALIZATION_MEMBER = "imported-specialization-member"
    VIRTUAL_SPECIALIZATION_MEMBER = "virtual-specialization-member"
    IMPORT_FROM_TEMPLATE_BASE = "import-from-template-base"
    IMPORT_FROM_EXPLICIT_BASE = "import-from-explicit-base"
    INHERIT_FROM_ALIASED_TEMPLATE_BASE = "inherit-from-aliased-template-base"

    @property
    def uses_directives(self) -> bool:
        return self in RANKED_CALLBACK_LOOKUPS or self in {
            CallbackLookup.USING_DIRECTIVE,
            CallbackLookup.DIRECTIVE_ALIAS,
            CallbackLookup.MULTIPLE_DIRECTIVES,
            CallbackLookup.TRANSITIVE_DIRECTIVE,
            CallbackLookup.MULTIPLE_TRANSITIVE_DIRECTIVES,
            CallbackLookup.QUALIFIED_DIRECTIVE,
            CallbackLookup.QUALIFIED_TRANSITIVE,
            CallbackLookup.QUALIFIED_SHADOW,
        }

    def declarations(self, namespace: str) -> tuple[str, str | None]:
        if self is CallbackLookup.NAMESPACE_ALIAS:
            return f"namespace selected = ::{namespace};\n", "selected::Item"
        if self is CallbackLookup.USING_DECLARATION:
            return f"using ::{namespace}::Item;\n", "Item"
        if self is CallbackLookup.CHAINED_IMPORT:
            return (
                f"namespace target = ::{namespace};\n"
                "namespace selected = target;\nusing selected::Item;\n",
                "Item",
            )
        if self is CallbackLookup.USING_DIRECTIVE:
            return f"using namespace ::{namespace};\n", "Item"
        if self is CallbackLookup.DIRECTIVE_ALIAS:
            return (
                f"namespace forwarded {{ namespace selected = ::{namespace}; }}\n"
                "using namespace forwarded;\n",
                "selected::Item",
            )
        if self in {
            CallbackLookup.MULTIPLE_DIRECTIVES,
            CallbackLookup.TRANSITIVE_DIRECTIVE,
            CallbackLookup.MULTIPLE_TRANSITIVE_DIRECTIVES,
        }:
            nominated = f"using namespace ::{namespace};\n"
            if self is not CallbackLookup.MULTIPLE_DIRECTIVES:
                nominated = (
                    f"namespace relay {{ {nominated}}}\nusing namespace relay;\n"
                )
            if self is not CallbackLookup.TRANSITIVE_DIRECTIVE:
                nominated = (
                    "namespace unrelated {}\nusing namespace unrelated;\n" + nominated
                )
            return nominated, "Item"
        if self is CallbackLookup.RANKED_DIRECTIVES:
            return (
                f"namespace nearest {{ namespace selected = ::{namespace}; }}\n"
                "using namespace ::farther;\nusing namespace nearest;\n",
                "selected::Item",
            )
        if self is CallbackLookup.RANKED_LEXICAL:
            return (
                f"namespace selected = ::{namespace};\nusing namespace ::farther;\n",
                "selected::Item",
            )
        if self is CallbackLookup.RANKED_TRANSITIVE:
            return (
                f"namespace relay {{ namespace nearest {{ namespace selected = ::{namespace}; }}\n"
                "using namespace nearest; }\n"
                "using namespace ::farther;\nusing namespace relay;\n",
                "selected::Item",
            )
        if self is CallbackLookup.QUALIFIED_DIRECTIVE:
            return (
                f"namespace selected {{ using namespace ::{namespace}; }}\n",
                "selected::Item",
            )
        if self is CallbackLookup.QUALIFIED_TRANSITIVE:
            return (
                f"namespace relay {{ using namespace ::{namespace}; }}\n"
                "namespace selected { using namespace relay; }\n",
                "::published::selected::Item",
            )
        if self is CallbackLookup.QUALIFIED_SHADOW:
            return (
                "namespace fallback { namespace entry = ::first; }\n"
                f"namespace relay {{ namespace entry = ::{namespace};\n"
                "using namespace fallback; }\n"
                "namespace selected { using namespace relay; }\n",
                "selected::entry::Item",
            )
        if self is CallbackLookup.CLASS_USING_ALIAS:
            return (
                f"struct Selected {{ using Item = ::{namespace}::Item; }};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.CLASS_TYPEDEF:
            return (
                f"struct Selected {{ typedef ::{namespace}::Item Item; }};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.NESTED_CLASS_ALIAS:
            return (
                f"struct Selected {{ struct Nested {{ using Target = ::{namespace}::Item;\n"
                "using Item = Target; }; };\n",
                "Selected::Nested::Item",
            )
        if self is CallbackLookup.INHERITED_CLASS_ALIAS:
            return (
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                "struct Selected : Base {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.TRANSITIVE_CLASS_ALIAS:
            return (
                f"namespace detail {{ struct Base {{ using Item = ::{namespace}::Item; }}; }}\n"
                "struct Relay : detail::Base {};\n"
                "struct Selected : ::published::Relay {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.BASE_USING_ALIAS:
            selected = "Base" if namespace == "first" else "Rival"
            return (
                "struct Base { using Item = ::first::Item; };\n"
                "struct Rival { using Item = ::published::first::Item; };\n"
                f"struct Selected : Rival, Base {{ using {selected}::Item; }};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.MULTIPLE_CLASS_BASES:
            return (
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                "struct Peer { struct Nested { using Item = int; }; };\n"
                "struct Selected : Peer, Base {};\n",
                "Selected::Item",
            )
        if self in {
            CallbackLookup.NONVIRTUAL_CLASS_DIAMOND,
            CallbackLookup.VIRTUAL_CLASS_DIAMOND,
        }:
            base = (
                "virtual Base"
                if self is CallbackLookup.VIRTUAL_CLASS_DIAMOND
                else "Base"
            )
            return (
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                f"struct Left : {base} {{}};\n"
                f"struct Right : {base} {{}};\n"
                "struct Selected : Left, Right {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.VIRTUAL_BASE_DOMINANCE:
            return (
                "struct Base { using Item = ::first::Item; };\n"
                f"struct Left : virtual Base {{ using Item = ::{namespace}::Item; }};\n"
                "struct Right : virtual Base {};\n"
                "struct Selected : Left, Right {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.INDIRECT_VIRTUAL_BASE_DOMINANCE:
            return (
                "struct Base { using Item = ::first::Item; };\n"
                "struct Relay : virtual Base {};\n"
                f"struct Left : Relay {{ using Item = ::{namespace}::Item; }};\n"
                "struct Right : virtual Base {};\n"
                "struct Selected : Right, Left {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.CONTAINED_VIRTUAL_BASE_DOMINANCE:
            return (
                "struct Base { using Item = ::first::Item; };\n"
                "struct Shared : Base {};\n"
                f"struct Left : virtual Shared {{ using Item = ::{namespace}::Item; }};\n"
                "struct Right : virtual Shared {};\n"
                "struct Selected : Left, Right {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.ALIASED_CLASS_BASE:
            base = "OldBase" if namespace == "first" else "NewBase"
            return (
                "struct OldBase { using Item = ::first::Item; };\n"
                "struct NewBase { using Item = ::published::first::Item; };\n"
                f"using SelectedBase = {base};\n"
                "struct Selected : SelectedBase {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.CHAINED_CLASS_BASE_ALIAS:
            return (
                "namespace route {\n"
                "struct Base;\n"
                "typedef Base Initial;\n"
                f"struct Base {{ using Item = ::{namespace}::Item; }};\n"
                "using Chain = Initial;\n"
                "}\n"
                "struct Base { using Item = int; };\n"
                "typedef const route::Chain SelectedBase;\n"
                "struct Selected : SelectedBase {};\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.ALIASED_VIRTUAL_DOMINANCE:
            base = "OldBase" if namespace == "first" else "NewBase"
            return (
                "struct Root { using Item = ::first::Item; };\n"
                "using RootAlias = Root;\n"
                "struct OldBase : virtual RootAlias { using Item = ::first::Item; };\n"
                "struct NewBase : virtual RootAlias { using Item = ::published::first::Item; };\n"
                f"using SelectedBase = {base};\n"
                "struct Peer : virtual Root {};\n"
                "struct Selected : Peer, SelectedBase {};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.CLASS_ALIAS_QUALIFIER:
            owner = "OldOwner" if namespace == "first" else "NewOwner"
            return (
                "struct OldOwner { using Item = ::first::Item; };\n"
                "struct NewOwner { using Item = ::published::first::Item; };\n"
                f"using Selected = const {owner};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.CHAINED_CLASS_ALIAS_QUALIFIER:
            return (
                "namespace detail {\n"
                "struct Owner;\ntypedef volatile Owner Forward;\n"
                f"struct Owner {{ using Item = ::{namespace}::Item; }};\n"
                "using Selected = Forward;\n}\n"
                "struct Owner { using Item = int; };\n"
                "using detail::Selected;\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.INHERITED_CLASS_ALIAS_QUALIFIER:
            owner = "OldOwner" if namespace == "first" else "NewOwner"
            return (
                "struct OldOwner { using Item = ::first::Item; };\n"
                "struct NewOwner { using Item = ::published::first::Item; };\n"
                f"struct Base {{ using Owner = const volatile {owner}; }};\n"
                "struct Peer { struct Nested { using Owner = int; }; };\n"
                "struct Selected : Peer, Base {};\n",
                "Selected::Owner::Item",
            )
        if self in {
            CallbackLookup.ALIAS_TEMPLATE_QUALIFIER,
            CallbackLookup.CHAINED_ALIAS_TEMPLATE_QUALIFIER,
            CallbackLookup.SPECIALIZED_ALIAS_TEMPLATE_QUALIFIER,
        }:
            owners = (
                "struct OldOwner { using Item = ::first::Item; };\n"
                "struct NewOwner { using Item = ::published::first::Item; };\n"
            )
            owner = "OldOwner" if namespace == "first" else "NewOwner"
            if self is CallbackLookup.ALIAS_TEMPLATE_QUALIFIER:
                return (
                    owners + f"template<class> using Pick = const {owner};\n"
                    "using Selected = Pick<OldOwner>;\n",
                    "Selected::Item",
                )
            if self is CallbackLookup.CHAINED_ALIAS_TEMPLATE_QUALIFIER:
                return (
                    owners + "namespace detail {\n"
                    "template<class T> using Bind = volatile T;\n"
                    "template<class T> using Relay = Bind<T>;\n"
                    f"using Selected = Relay<{owner}>;\n"
                    "}\nusing detail::Selected;\n",
                    "::published::Selected::Item",
                )
            selected = "false" if namespace == "first" else "true"
            return (
                owners + "template<bool> struct Choice;\n"
                "template<> struct Choice<false> { using Target = OldOwner; };\n"
                "template<> struct Choice<true> { using Target = NewOwner; };\n"
                "template<bool B> using Pick = typename Choice<B>::Target;\n"
                f"using Selected = Pick<{selected}>;\n",
                "Selected::Item",
            )
        if self is CallbackLookup.CLASS_SPECIALIZATION_QUALIFIER:
            return (
                "template<class T> struct Box { using Item = T; };\n"
                f"using Selected = Box<::{namespace}::Item>;\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n",
                "Selected::Item",
            )
        if self is CallbackLookup.FORWARD_SPECIALIZATION_QUALIFIER:
            selected = "Left" if namespace == "first" else "Right"
            return (
                "template<bool> struct Box;\n"
                "template<> struct Box<false>;\n"
                "template<> struct Box<true>;\n"
                "using Left = Box<false>;\nusing Right = Box<true>;\n"
                "template<> struct Box<false> { using Item = ::first::Item; };\n"
                "template<> struct Box<true> { using Item = ::published::first::Item; };\n"
                f"using Selected = {selected};\n",
                "Selected::Item",
            )
        if self is CallbackLookup.ALIASED_SPECIALIZATION_QUALIFIER:
            return (
                "namespace detail {\n"
                "template<class T> struct Box { using Item = T; };\n"
                "template<class T> using Relay = const Box<T>;\n"
                f"using Selected = Relay<::{namespace}::Item>;\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n"
                "}\nusing detail::Selected;\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.INHERITED_SPECIALIZATION_MEMBER:
            owner = "Left" if namespace == "first" else "Right"
            return (
                "namespace detail {\n"
                "struct Left { using Item = ::first::Item; };\n"
                "struct Right { using Item = ::published::first::Item; };\n"
                "}\n"
                "struct Left { using Item = int; };\n"
                f"using Base = detail::{owner};\n"
                "template<bool> struct Box;\n"
                "template<> struct Box<false>;\n"
                "using Selected = Box<false>;\n"
                "template<> struct Box<false> : Base {};\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n",
                "Selected::Item",
            )
        if self is CallbackLookup.IMPORTED_SPECIALIZATION_MEMBER:
            owner = "Left" if namespace == "first" else "Right"
            return (
                "struct Left { using Item = ::first::Item; };\n"
                "struct Right { using Item = ::published::first::Item; };\n"
                "template<class T> struct Box : Left, Right { using typename T::Item; };\n"
                f"using Selected = Box<{owner}>;\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n",
                "Selected::Item",
            )
        if self is CallbackLookup.VIRTUAL_SPECIALIZATION_MEMBER:
            return (
                "struct Root { using Item = ::first::Item; };\n"
                "struct Left : virtual Root {};\n"
                f"struct Right : virtual Root {{ using Item = ::{namespace}::Item; }};\n"
                "template<bool> struct Box : ::published::Left, ::published::Right {};\n"
                "using Selected = Box<true>;\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.IMPORT_FROM_TEMPLATE_BASE:
            return (
                "template<class T> struct Base { using Item = T; };\n"
                "template<class T> struct Box : Base<::first::Item>, Base<::published::first::Item> {\n"
                "  using typename Base<T>::Item;\n"
                "};\n"
                f"using Selected = Box<::{namespace}::Item>;\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n",
                "Selected::Item",
            )
        if self is CallbackLookup.IMPORT_FROM_EXPLICIT_BASE:
            owner = "FirstBase" if namespace == "first" else "SecondBase"
            return (
                "template<bool> struct Base;\n"
                "template<> struct Base<false>;\ntemplate<> struct Base<true>;\n"
                "using FirstBase = Base<false>;\nusing SecondBase = Base<true>;\n"
                "template<> struct Base<false> { typedef ::first::Item Item; };\n"
                "template<> struct Base<true> { typedef ::published::first::Item Item; };\n"
                "template<bool> struct Box;\n"
                "template<> struct Box<true> : FirstBase, SecondBase {\n"
                f"  using {owner}::Item;\n"
                "};\n"
                "using Selected = Box<true>;\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n",
                "::published::Selected::Item",
            )
        if self is CallbackLookup.INHERIT_FROM_ALIASED_TEMPLATE_BASE:
            return (
                "template<class T> struct Base { using Item = T; };\n"
                f"using ChosenBase = Base<::{namespace}::Item>;\n"
                "template<bool> struct Box : ChosenBase {};\n"
                "using Selected = Box<true>;\n"
                f"static_assert(__is_same(Selected::Item, ::{namespace}::Item));\n",
                "Selected::Item",
            )
        return "", None


RANKED_CALLBACK_LOOKUPS = {
    CallbackLookup.RANKED_DIRECTIVES,
    CallbackLookup.RANKED_LEXICAL,
    CallbackLookup.RANKED_TRANSITIVE,
}
CLASS_CALLBACK_LOOKUPS = {
    CallbackLookup.CLASS_USING_ALIAS,
    CallbackLookup.CLASS_TYPEDEF,
    CallbackLookup.NESTED_CLASS_ALIAS,
    CallbackLookup.INHERITED_CLASS_ALIAS,
    CallbackLookup.TRANSITIVE_CLASS_ALIAS,
    CallbackLookup.BASE_USING_ALIAS,
    CallbackLookup.MULTIPLE_CLASS_BASES,
    CallbackLookup.NONVIRTUAL_CLASS_DIAMOND,
    CallbackLookup.VIRTUAL_CLASS_DIAMOND,
    CallbackLookup.VIRTUAL_BASE_DOMINANCE,
    CallbackLookup.INDIRECT_VIRTUAL_BASE_DOMINANCE,
    CallbackLookup.CONTAINED_VIRTUAL_BASE_DOMINANCE,
    CallbackLookup.ALIASED_CLASS_BASE,
    CallbackLookup.CHAINED_CLASS_BASE_ALIAS,
    CallbackLookup.ALIASED_VIRTUAL_DOMINANCE,
    CallbackLookup.CLASS_ALIAS_QUALIFIER,
    CallbackLookup.CHAINED_CLASS_ALIAS_QUALIFIER,
    CallbackLookup.INHERITED_CLASS_ALIAS_QUALIFIER,
    CallbackLookup.ALIAS_TEMPLATE_QUALIFIER,
    CallbackLookup.CHAINED_ALIAS_TEMPLATE_QUALIFIER,
    CallbackLookup.SPECIALIZED_ALIAS_TEMPLATE_QUALIFIER,
    CallbackLookup.CLASS_SPECIALIZATION_QUALIFIER,
    CallbackLookup.FORWARD_SPECIALIZATION_QUALIFIER,
    CallbackLookup.ALIASED_SPECIALIZATION_QUALIFIER,
    CallbackLookup.INHERITED_SPECIALIZATION_MEMBER,
    CallbackLookup.IMPORTED_SPECIALIZATION_MEMBER,
    CallbackLookup.VIRTUAL_SPECIALIZATION_MEMBER,
    CallbackLookup.IMPORT_FROM_TEMPLATE_BASE,
    CallbackLookup.IMPORT_FROM_EXPLICIT_BASE,
    CallbackLookup.INHERIT_FROM_ALIASED_TEMPLATE_BASE,
}
