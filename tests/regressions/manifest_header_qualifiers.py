# SPDX-License-Identifier: Apache-2.0
"""Bug classes in compiler-derived header declaration qualifiers."""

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
)
