"""One enclosing declarator over a C++ parameter payload.

The selector keeps every semantic payload/form combination. Source spelling
variants belong to the same class only where [dcl.fct] removes the difference.
"""

from dataclasses import dataclass

from .single_factors import FUNDAMENTALS, TYPES

PREAMBLE = (
    TYPES
    + """
namespace owners { struct A; struct B; }
namespace sibling { struct A; }
"""
)

PAYLOADS = tuple(t for t in FUNDAMENTALS if t != "void") + (
    "Record",
    "Choice",
    "Plain",
    "Scoped",
    "Box<int>",
)

# Keep member qualifiers, the callback parameter, and array element shape
# inside the declaration. {cv} applies only to the outer parameter itself.
FORMS = {
    "value": "{type}{cv}{name}",
    "pointer": "{type} *{cv}{name}",
    "pointer-to-pointer": "{type} **{cv}{name}",
    "lvalue-reference": "{type} &{name}",
    "rvalue-reference": "{type} &&{name}",
    "array": "{type}{name}[{bound}]",
    "matrix": "{type}{name}[{bound}][2]",
    "array-reference": "{type} (&{name})[2]",
    "callback": "int (*{cv}{name})({type})",
    "callback-reference": "int (&{name})({type})",
    "variadic-callback": "int (*{cv}{name})({type}, ...)",
    "data-member": "{type} owners::A::*{cv}{name}",
    "data-member-reference": "{type} owners::A::*&{name}",
    "array-member": "{type} (owners::A::*{cv}{name})[2]",
    "method-member": "int (owners::A::*{cv}{name})({type}) const",
    "method-member-pointer": "int (owners::A::* const *{cv}{name})({type}) const",
}

# Sibling changes that must stay distinguishable despite sharing a family.
# Each direction is useful when the checker classifies the change by direction.
BOUNDARIES = {
    "inner-extent": ("int [3][2]", "int [3][4]", 2011),
    "array-reference-extent": ("int (&)[2]", "int (&)[4]", 2011),
    "pointee-cv": ("int *", "const int *", 2011),
    "intermediate-cv": ("int **", "int *const *", 2011),
    "reference-to-const-pointer": ("int *&", "int *const &", 2011),
    "callback-variadic": ("int (*)(int)", "int (*)(int, ...)", 2011),
    "callback-ellipsis-only": ("int (*)(int, ...)", "int (*)(...)", 2011),
    "callback-noexcept": ("int (*)(int)", "int (*)(int) noexcept", 2017),
    "member-owner": ("int owners::A::*", "int sibling::A::*", 2011),
    "member-element-cv": ("int owners::A::*", "const int owners::A::*", 2011),
    "reference-to-const-member-pointer": (
        "int owners::A::*&",
        "int owners::A::*const &",
        2011,
    ),
    "member-array-extent": ("int (owners::A::*)[2]", "int (owners::A::*)[4]", 2011),
    "method-owner": ("int (owners::A::*)(int)", "int (sibling::A::*)(int)", 2011),
    "method-cv": ("int (owners::A::*)(int)", "int (owners::A::*)(int) const", 2011),
    "method-ref": ("int (owners::A::*)(int) &", "int (owners::A::*)(int) &&", 2011),
    "method-noexcept": (
        "int (owners::A::*)(int) const &",
        "int (owners::A::*)(int) const & noexcept",
        2017,
    ),
    "method-variadic": (
        "int (owners::A::*)(int) const",
        "int (owners::A::*)(int, ...) const",
        2011,
    ),
}


@dataclass(frozen=True)
class ParameterCase:
    name: str
    family: str
    old: str
    new: str
    canonical: str
    same_type: bool
    representative: str
    spelling_control: bool

    @property
    def selected(self) -> bool:
        return self.name == self.representative or self.spelling_control


def callback_noexcept_case(
    before: tuple[bool, bool], after: tuple[bool, bool]
) -> ParameterCase:
    """One pair of callback spellings, compiled under both linkage kinds."""

    def spelling(state: tuple[bool, bool]) -> str:
        value, alternate = state
        suffix = (
            f" noexcept({str(value).lower()})"
            if alternate
            else " noexcept"
            if value
            else ""
        )
        return "int (*)(int)" + suffix

    old, new = int(before[0]), int(after[0])
    return ParameterCase(
        f"callback-noexcept-{old}{new}-{int(before[1])}{int(after[1])}",
        "callback-noexcept",
        spelling(before),
        spelling(after),
        spelling((after[0], False)),
        old == new,
        f"callback-noexcept-{old}{new}-00",
        False,
    )


MEMBER_REF_QUALIFIERS = ("", " &", " &&")
MemberPointerState = tuple[int, bool, bool]


def member_pointer_spelling(state: MemberPointerState) -> str:
    ref, no_throw, alternate = state
    spec = (
        f" noexcept({str(no_throw).lower()})"
        if alternate
        else (" noexcept" if no_throw else "")
    )
    return "int (owners::A::*)(int)" + MEMBER_REF_QUALIFIERS[ref] + spec


def member_pointer_case(
    before: MemberPointerState, after: MemberPointerState
) -> ParameterCase:
    pair = f"{before[0]}{int(before[1])}_{after[0]}{int(after[1])}"
    return ParameterCase(
        f"member-pointer-qualifiers-{pair}-{int(before[2])}{int(after[2])}",
        "member-pointer-qualifiers",
        member_pointer_spelling(before),
        member_pointer_spelling(after),
        member_pointer_spelling((after[0], after[1], False)),
        before[:2] == after[:2],
        f"member-pointer-qualifiers-{pair}-00",
        False,
    )


def parameter_cases(year: int) -> tuple[ParameterCase, ...]:
    """Enumerate one fixed old signature per form and the boundary transitions."""
    rows = []
    for family, pattern in FORMS.items():
        old = pattern.format(type="int", bound=3, name="", cv="")
        alternate = pattern.format(type="int", bound=7, name=" arg", cv=" const")
        for index, payload in enumerate(PAYLOADS):
            if payload == "char8_t" and year < 2020:
                continue
            canonical = pattern.format(type=payload, bound=3, name="", cv="")
            # The second spelling always names an otherwise unused parameter.
            # For value/pointer forms the third adds top-level cv; for arrays
            # it changes the adjusted outer bound. A reference cannot be
            # cv-qualified, so leave its third spelling out.
            variants = [
                canonical,
                pattern.format(type=payload, bound=3, name=" arg", cv=""),
            ]
            if "{cv}" in pattern or "{bound}" in pattern:
                variants.append(
                    pattern.format(type=payload, bound=7, name=" arg", cv=" const")
                )
            representative = f"{family}-{index}-0"
            rows.extend(
                ParameterCase(
                    f"{family}-{index}-{variant}",
                    family,
                    old,
                    new,
                    canonical,
                    payload == "int",
                    representative,
                    payload == "int"
                    and new == alternate
                    and variant == len(variants) - 1,
                )
                for variant, new in enumerate(variants)
            )
    for name, (before, after, since) in BOUNDARIES.items():
        if year >= since:
            for direction, (old, new) in enumerate(((before, after), (after, before))):
                key = f"{name}-{direction}"
                rows.append(ParameterCase(key, name, old, new, new, False, key, False))
    return tuple(rows)
