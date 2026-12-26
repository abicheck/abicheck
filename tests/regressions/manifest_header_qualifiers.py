# SPDX-License-Identifier: Apache-2.0
"""Bug classes in compiler-derived qualifiers and deletion of header declarations."""

from __future__ import annotations

from .bug_class_schema import BugClass

HEADER_QUALIFIER_BUG_CLASSES = (
    BugClass(
        id="extraction.exception_expression_qualifier_boundaries",
        invariant=(
            "Parentheses preserve a literal noexcept condition, and tokens inside "
            "an exception expression belong to that expression. The extracted "
            "exception and member qualifiers agree with the compiled declaration. "
            "An evaluated condition belongs to the referenced declaration and "
            "an unevaluated condition remains unobserved."
        ),
        fixed_by=(2273,),
        seed_tests=(
            "tests/test_noexcept_header_backends.py",
            "tests/test_sycl_icpx.py",
        ),
        public_surfaces=("cli",),
        axes={
            "frontend": ("clang", "castxml"),
            "sycl_sdk": ("DPC++", "AdaptiveCpp"),
            "condition": (
                "boolean",
                "integer",
                "member expression",
                "throw expression",
                "compiler-evaluated expression",
                "ambiguous overload",
            ),
        },
    ),
    BugClass(
        id="extraction.castxml_deleted_declaration_omitted",
        invariant=(
            "A public deleted method or comparison missing from CastXML needs "
            "a positive deletion on the matching Clang declaration. An absent "
            "export, an inactive declaration or a deleted sibling overload "
            "cannot establish deletion."
        ),
        fixed_by=(2207,),
        seed_tests=(
            "tests/test_comparison_families.py",
            "tests/test_castxml_deleted_methods.py",
        ),
        public_surfaces=("abicheck.dumper.dump", "abicheck.checker.compare"),
        axes={
            "method": ("overloaded", "const", "comparison"),
            "evidence": ("deleted", "removed", "inactive", "no Clang"),
        },
    ),
    BugClass(
        id="extraction.header_only_name_unobserved",
        invariant=(
            "A name, template or attribute that only a header states is compared "
            "as written. A finding is reported exactly when a client that used "
            "the old declaration stops compiling or compiles to another "
            "result; a renamed template parameter, an equivalent spelling or a "
            "new home the old name still finds is no change."
        ),
        fixed_by=(2408,),
        seed_tests=(
            "tests/test_source_names_integration.py",
            "tests/test_template_declarations_integration.py",
            "tests/unit/compare/test_template_declarations.py",
            "tests/test_api_names_integration.py",
            "tests/test_public_macro_definitions.py",
            "tests/test_header_body_change.py",
        ),
        public_surfaces=("cli",),
        axes={
            "frontend": ("castxml", "clang"),
            "construct": (
                "using-declaration",
                "namespace alias",
                "hidden base member",
                "deleted overload",
                "class, function, variable and alias template",
                "template parameter list, specialization and body",
                "explicit instantiation declaration",
                "lambda call operator",
                "attribute",
                "friend",
                "inline namespace",
                "nested class",
                "member initializer",
                "object-like and function-like macro",
                "inline, constexpr, static and member function body",
            ),
        },
    ),
    BugClass(
        id="extraction.language_guessed_per_side",
        invariant=(
            "Without a declared language, two releases whose headers can be "
            "read again are read in one: the "
            "report equals the one with compile.lang: c++ declared, whichever "
            "release's headers show C++. A library that exports a declared "
            "function under its plain name stays C, and a stored snapshot read "
            "as C proves neither a linkage nor the absence of implicit members; it "
            "cannot be read again, so a change only C++ shows can stay unseen."
        ),
        fixed_by=(2441,),
        seed_tests=(
            "tests/test_common_header_language.py",
            "tests/unit/workflows/test_common_language.py",
        ),
        public_surfaces=("cli",),
        axes={
            "frontend": ("castxml", "clang"),
            "direction": ("gains", "loses"),
            "edit": ("noexcept", "class", "constructor", "destructor", "parameter"),
            "operands": ("live", "stored", "mixed"),
        },
    ),
    BugClass(
        id="compare.implicit_member_semantics",
        invariant=(
            "A special member is lost only when the operation it provided is. "
            "Destructor exception specifications, array cookies and the "
            "by-value convention follow from the members as the compiler sees "
            "them, not from how the header spells them."
        ),
        fixed_by=(2408,),
        seed_tests=(
            "tests/test_cxx_abi_rules_integration.py",
            "tests/test_trivial_copy_use.py",
            "tests/test_aggregate_initialization.py",
        ),
        public_surfaces=("cli",),
        axes={
            "frontend": ("castxml", "clang", "hybrid"),
            "operation": (
                "default",
                "copy",
                "move",
                "assign",
                "aggregate",
                "destroy",
                "delete[]",
            ),
            "oracle": ("client compile", "allocation size", "old client run"),
        },
    ),
)
