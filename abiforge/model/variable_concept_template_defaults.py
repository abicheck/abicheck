"""Defaults selecting a variable template and a concept independently."""

from __future__ import annotations

from .simple_template_names import State

HEADS = ("variable-tt-parameter", "concept-tt-parameter")
MIN_EDITION = 2026
HOLDERS = ("VariableHolder", "ConceptHolder")
DEFAULTS = (("Small", "Large"), ("Accepts", "Rejects"))
PROBES = (
    ("VariableHolder<>::variable_value == 1", "VariableHolder<>::variable_value == 2"),
    ("ConceptHolder<>::accepted", "!ConceptHolder<>::accepted"),
)


def header(state: State) -> str:
    variable, concept, form = state
    variable_name, concept_name = DEFAULTS[0][variable], DEFAULTS[1][concept]
    spellings = (
        ("", variable_name, concept_name),
        (
            f"#define VARIABLE_DEFAULT {variable_name}\n#define CONCEPT_DEFAULT {concept_name}\n",
            "VARIABLE_DEFAULT",
            "CONCEPT_DEFAULT",
        ),
        ("#define SAME(x) x\n", f"SAME({variable_name})", f"SAME({concept_name})"),
        (
            f"#define VARIABLE_LEAF {variable_name}\n#define CONCEPT_LEAF {concept_name}\n"
            "#define VARIABLE_DEFAULT VARIABLE_LEAF\n#define CONCEPT_DEFAULT CONCEPT_LEAF\n",
            "VARIABLE_DEFAULT",
            "CONCEPT_DEFAULT",
        ),
    )
    macros, variable_arg, concept_arg = spellings[form]
    return (
        'extern "C" int anchor();\n'
        "template<class> constexpr int Small = 1;\n"
        "template<class> constexpr int Large = 2;\n"
        "template<class T> concept Accepts = sizeof(T) > 0;\n"
        "template<class T> concept Rejects = sizeof(T) == 0;\n"
        + macros
        + f"template<template<class> auto V = {variable_arg}> struct VariableHolder "
        "{ static constexpr int variable_value = V<int>; };\n"
        + f"template<template<class> concept C = {concept_arg}> struct ConceptHolder "
        "{ static constexpr bool accepted = C<int>; };\n"
    )
