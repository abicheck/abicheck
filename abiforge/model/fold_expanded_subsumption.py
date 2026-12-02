"""Folded overload constraints with independent operator and atomic-identity edits."""

from __future__ import annotations

from .lambda_constraints import State

HEADS = ("fold-expression", "requires-clause", "type-constraint")
LOGICAL_OPERATOR_HEAD = "operator-or-punctuator"
FORMS = 4
COMPOUND_FORMS = 8
PREFERRED = "api::select(long (type-param-0...))"
FALLBACK = "api::select(short (type-param-0...))"
TYPES = ("None", "Both", "BaseOnly")
RETURN_TYPES = {1: "short", 2: "long"}
ERRORS = {0: "no matching function", 3: "ambiguous"}
PACKS = tuple(
    tuple(value for value in range(3) if mask & (1 << value)) for mask in range(8)
)
CONTROLS = ((1, 0, 1), (2, 1, 2), (2, 2))


def header(
    state: State, *, compound: bool = False, base_disjunction: bool = False
) -> str:
    form, trailing = state
    concept = "TwinStrict" if form & 2 else "Strict"
    operator = "||" if form & 1 else "&&"
    parameter = "Args" if trailing else "Ts"
    operand = f"{concept}<{parameter}>"
    if compound:
        base = "Twin" if form & 2 else "Base"
        inner = "||" if form & 4 else "&&"
        operand = f"({base}<{parameter}> {inner} Extra<{parameter}>)"
    fold = f"({operand} {operator} ...)"
    extra = (
        "template<class T> concept Extra = requires { typename T::strict; };\n"
        if compound
        else ""
    )
    declaration = (
        f"long select({parameter}...) requires {fold};"
        if trailing
        else f"requires {fold}\nlong select({parameter}...);"
    )
    base_operator = "||" if base_disjunction else "&&"
    source = f"""extern "C" int anchor();
namespace api {{
struct None {{}};
struct BaseOnly {{ using base = int; }};
struct Both {{ using base = int; using strict = int; }};
template<class T> concept Base = requires {{ typename T::base; }};
template<class T> concept Twin = requires {{ typename T::base; }};
template<class T> concept Strict = Base<T> && requires {{ typename T::strict; }};
template<class T> concept TwinStrict = Twin<T> && requires {{ typename T::strict; }};
{extra}template<class... Ts> requires (Base<Ts> {base_operator} ...)
short select(Ts...);
template<class... {parameter}>
{declaration}
}}
"""
    if base_disjunction and trailing:
        return source.replace(" && ", " and ").replace(" || ", " or ")
    return source


def client(pack: tuple[int, ...], selected: int | None = None) -> str:
    arguments = ", ".join(f"api::{TYPES[k]}{{}}" for k in pack)
    source = f"using Selected = decltype(api::select({arguments}));\n"
    if selected is not None:
        source += (
            f"static_assert(__is_same(Selected, {RETURN_TYPES[selected]}),"
            ' "selected overload");\n'
        )
    return source


def resolution(
    form: int, pack: tuple[int, ...], *, expanded: bool, base_disjunction: bool = False
) -> int:
    """Use candidate viability and the modeled fold-subsumption relation."""
    base_elements = (value != 0 for value in pack)
    base = any(base_elements) if base_disjunction else all(base_elements)
    elements = tuple(value != 0 if form & 4 else value == 1 for value in pack)
    preferred = any(elements) if form & 1 else all(elements)
    if base and preferred:
        if expanded and (form & 3) == int(base_disjunction):
            return 1 if form & 4 else 2
        return 3
    if preferred:
        return 2
    return int(base)
