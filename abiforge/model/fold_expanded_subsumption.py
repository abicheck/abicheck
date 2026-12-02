"""Folded overload constraints with independent operator and atomic-identity edits."""

from __future__ import annotations

from .lambda_constraints import State

HEADS = ("fold-expression", "requires-clause", "type-constraint")
FORMS = 4
PREFERRED = "api::select(long (type-param-0...))"
FALLBACK = "api::select(short (type-param-0...))"
TYPES = ("None", "Both", "BaseOnly")
RETURN_TYPES = {1: "short", 2: "long"}
ERRORS = {0: "no matching function", 3: "ambiguous"}
PACKS = tuple(
    tuple(value for value in range(3) if mask & (1 << value)) for mask in range(8)
)
CONTROLS = ((1, 0, 1), (2, 1, 2), (2, 2))


def header(state: State) -> str:
    form, trailing = state
    concept = "TwinStrict" if form & 2 else "Strict"
    operator = "||" if form & 1 else "&&"
    parameter = "Args" if trailing else "Ts"
    fold = f"({concept}<{parameter}> {operator} ...)"
    declaration = (
        f"long select({parameter}...) requires {fold};"
        if trailing
        else f"requires {fold}\nlong select({parameter}...);"
    )
    return f"""extern "C" int anchor();
namespace api {{
struct None {{}};
struct BaseOnly {{ using base = int; }};
struct Both {{ using base = int; using strict = int; }};
template<class T> concept Base = requires {{ typename T::base; }};
template<class T> concept Twin = requires {{ typename T::base; }};
template<class T> concept Strict = Base<T> && requires {{ typename T::strict; }};
template<class T> concept TwinStrict = Twin<T> && requires {{ typename T::strict; }};
template<class... Ts> requires (Base<Ts> && ...)
short select(Ts...);
template<class... {parameter}>
{declaration}
}}
"""


def client(pack: tuple[int, ...], selected: int | None = None) -> str:
    arguments = ", ".join(f"api::{TYPES[k]}{{}}" for k in pack)
    source = f"using Selected = decltype(api::select({arguments}));\n"
    if selected is not None:
        source += (
            f"static_assert(__is_same(Selected, {RETURN_TYPES[selected]}),"
            ' "selected overload");\n'
        )
    return source


def resolution(form: int, pack: tuple[int, ...], *, expanded: bool) -> int:
    """Use candidate viability and the modeled fold-subsumption relation."""
    base = all(value != 0 for value in pack)
    strict = tuple(value == 1 for value in pack)
    preferred = any(strict) if form & 1 else all(strict)
    if base and preferred:
        return 2 if expanded and form == 0 else 3
    if preferred:
        return 2
    return int(base)
