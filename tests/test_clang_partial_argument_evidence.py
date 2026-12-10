# SPDX-License-Identifier: Apache-2.0
"""Partial-specialization identity requires unambiguous Clang AST evidence."""

import pytest

from abicheck.extract.headers.clang.explicit_specialization_records import (
    _associated_requirement,
)
from abicheck.extract.headers.clang.nested_partial_arguments import (
    _scalar_reference,
    bitint_aliases,
    resolve_bitint_argument,
)


def _node(kind, *children, **attributes):
    return {"kind": kind, "inner": list(children), **attributes}


def _reference(key="width", spelling="int", kind="NonTypeTemplateParmDecl"):
    return _node(
        "DeclRefExpr",
        type={"qualType": spelling},
        referencedDecl={"kind": kind, "id": key},
    )


def _cast(reference, spelling="unsigned int"):
    return _node(
        "ImplicitCastExpr",
        reference,
        castKind="IntegralCast",
        type={"qualType": spelling},
    )


def _expansion(*items):
    return _node("PackExpansionExpr", *items)


def _substitution(reference):
    return _node(
        "SubstNonTypeTemplateParmExpr", _node("NonTypeTemplateParmDecl"), reference
    )


@pytest.mark.parametrize(
    ("reference", "written", "bound", "in_expansion", "expected"),
    [
        (_reference(), "Width", "int", False, "non-type-parameter-0-1"),
        (
            _cast(_reference()),
            "Width",
            "int",
            False,
            "static_cast<unsigned int>(non-type-parameter-0-1)",
        ),
        (_cast(_reference(), "double"), "Width", "int", False, None),
        (_cast(_reference(spelling="auto")), "Width", "auto", False, None),
        (_expansion(_reference()), "Width...", "int", False, None),
        (_expansion(_reference()), "Width", "int...", False, None),
        (_expansion(), "Width...", "int...", False, None),
        (
            _expansion(_substitution(_reference())),
            "Width...",
            "int...",
            False,
            "non-type-parameter-0-1...",
        ),
        (
            _expansion(_node("SubstNonTypeTemplateParmExpr")),
            "Width...",
            "int...",
            False,
            None,
        ),
        (_reference(), "Width", "int...", False, None),
        (_reference(), "Width", "int...", True, "non-type-parameter-0-1"),
        (_reference(key="other"), "Width", "int", False, None),
        (_reference(kind="VarDecl"), "Width", "int", False, None),
        (_reference(spelling="long"), "Width", "int", False, None),
        (_reference(), "Unbound", "int", False, None),
        (
            _reference(spelling="Box<T>"),
            "Width",
            "Box<1>",
            False,
            "class-non-type-parameter-0-1",
        ),
        (_reference(spelling="Box<int>"), "Width", "Other<1>", False, None),
        (_node("IntegerLiteral", value="8"), "Width", "int", False, None),
    ],
)
def test_scalar_argument_must_agree_with_local_binding(
    reference, written, bound, in_expansion, expected
):
    observed = _scalar_reference(
        _node("TemplateArgument", reference),
        written,
        {"width": (bound, 0, 1), "other": ("int", 0, 2)},
        {"Width": "width"},
        in_type_expansion=in_expansion,
    )
    assert observed == (None if expected is None else (expected, "width"))


def test_bitint_width_requires_a_known_alias_and_integer_binder():
    bitint = _node(
        "DependentBitIntType", id="width-type", type={"qualType": "unsigned _BitInt(N)"}
    )
    declaration = _node(
        "TypeAliasTemplateDecl",
        _node("NonTypeTemplateParmDecl", name="N", type={"qualType": "int"}),
        _node("TypeAliasDecl", bitint, name="Bits"),
    )
    root = _node(
        "TranslationUnitDecl",
        _node("NamespaceDecl", declaration, _node("TypeAliasTemplateDecl", bitint)),
    )
    aliases = bitint_aliases(root)
    assert aliases == {"width-type": {"Bits"}}
    bindings = {"n": ("int", 0, 0), "type": ("auto", 0, 1)}
    names = {"N": "n", "T": "type"}

    for spelling in ("unsigned _BitInt(N)", "types::Bits<N>"):
        assert resolve_bitint_argument(
            bitint, spelling, bindings, names, aliases.__getitem__
        ) == ("unsigned _BitInt(non-type-parameter-0-0)", "n")
    for spelling in (
        "_BitInt(N)",
        "Other<N>",
        "Bits<N, T>",
        "Bits<Unknown>",
        "Bits<T>",
        "N",
    ):
        assert (
            resolve_bitint_argument(
                bitint, spelling, bindings, names, aliases.__getitem__
            )
            is None
        )


def _template_argument(node):
    return _node("TemplateArgument", node)


def _lookup(*ids, kind="FunctionTemplateDecl", **attributes):
    return _node(
        "UnresolvedLookupExpr",
        _template_argument(_node("BuiltinType", type={"qualType": "int"})),
        lookups=[{"kind": kind, "id": key} for key in ids],
        **attributes,
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        (_node("CallExpr", _lookup("a", "also_a")), "ns::allowed<int>()"),
        (_node("CallExpr", _lookup("a", "b")), None),
        (_node("CallExpr", _lookup("missing")), None),
        (_node("CallExpr", _lookup("a", kind="FunctionDecl")), None),
        (_node("CallExpr", _lookup()), None),
        (_node("CallExpr", _lookup("a"), _node("IntegerLiteral")), None),
        (_node("ParenExpr"), None),
        (
            _lookup("variable", kind="VarTemplateDecl", usesADL=False),
            "ns::predicate<int>",
        ),
        (_lookup("variable", kind="VarTemplateDecl", usesADL=True), None),
        (_lookup("a", kind="FunctionTemplateDecl", usesADL=False), None),
        (_node("ConceptSpecializationExpr", _node("ConceptDecl")), None),
    ],
)
def test_associated_requirement_rejects_unresolved_or_ambiguous_lookups(
    expression, expected
):
    names = {
        "a": "ns::allowed",
        "also_a": "ns::allowed",
        "b": "other::allowed",
        "variable": "ns::predicate",
    }

    assert (
        _associated_requirement(
            expression, lambda node: "ns::Constraint", names.get, {}
        )
        == expected
    )


def test_concept_constraint_preserves_typed_arguments_and_parameter_packs():
    enumerator = _node(
        "DeclRefExpr", referencedDecl={"kind": "EnumConstantDecl", "id": "value"}
    )
    expression = _node(
        "ConceptSpecializationExpr",
        _node(
            "ImplicitConceptSpecializationDecl",
            _template_argument(_node("ConstantExpr", enumerator, value="2")),
            _template_argument(_node("RecordType", decl={"id": "record"})),
            _template_argument(
                _node(
                    "PackExpansionType", _node("TemplateTypeParmType", depth=0, index=1)
                )
            ),
        ),
    )
    names = {"value": "ns::Mode::Enabled", "record": "ns::Item"}
    assert _associated_requirement(
        expression, lambda node: "ns::Constraint", names.get, {(0, 1): True}
    ) == ("ns::Constraint<ns::Mode(2), ns::Item, type-parameter-0-1...>")
    assert (
        _associated_requirement(
            expression, lambda node: "ns::Constraint", names.get, {(0, 1): False}
        )
        is None
    )
