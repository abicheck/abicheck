"""Respellings an unchanged Itanium mangled name vouches for.

A parameter respelled from a typedef to the canonical type it names (or back)
under an unchanged ``_Z`` key is the same type: the mangled name encodes the
canonical type, so header spellings alone must not report it as
``FUNC_PARAMS_CHANGED`` (catalog case95). The same holds for a template
specialization written with or without its default arguments
(``accessor<float>`` and ``accessor<float, 1>``) and for an alias inside a
template argument.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from ..model.encoded_type_match import BUILTIN_TYPE_NAMES, SpellingMatch, spelling_match
from ..model.execution_cache import memoized
from ..model.mangled_name import itanium_scope_components
from ..model.name_heuristics import (
    LazyFactInput,
    NameHeuristicEffect,
    StructuralFact,
    register_name_heuristic,
)
from .qualified_name_normalization import strip_inline_abi_namespaces

if TYPE_CHECKING:
    from ..model.declarations import Function


def _core_leaf(spelling: str) -> str | None:
    """The unqualified type name *spelling* names once cv and declarator
    sigils are stripped, or None when it is not a single name."""
    core = spelling.replace("*", " ").replace("&", " ").split()
    core = [t for t in core if t not in ("const", "volatile")]
    if len(core) != 1:
        return None
    return core[0].rsplit("::", 1)[-1]


def typedef_like(spelling: str) -> bool:
    """Whether *spelling* names a (possibly qualified) user type -- a typedef
    candidate -- rather than a builtin, once cv and declarator sigils are
    stripped."""
    leaf = _core_leaf(spelling)
    return leaf is not None and leaf.isidentifier() and leaf not in BUILTIN_TYPE_NAMES


def _respells(typedef_side: str, encoded: str) -> bool:
    """Whether *typedef_side* can be another name for *encoded*: a user type
    name that is not the encoded type's own name (``Cfg`` for an encoded
    ``Cfg*`` is a pointer-level change, not a respelling)."""
    return typedef_like(typedef_side) and _core_leaf(typedef_side) != _core_leaf(
        encoded
    )


def _mangled_param_types(mangled: str) -> tuple[str, ...] | None:
    """The parameter types an Itanium mangled name encodes (canonical,
    scope-unqualified), or ``None`` for a name that encodes none."""
    from ..demangle import demangle_one_batched
    from ..model.special_member_identity import demangled_params

    text = demangle_one_batched(mangled)
    return demangled_params(text) if text else None


def encodes_result(mangled: str) -> bool:
    """Whether *mangled* names a conversion function: the target type is the name
    (Itanium ABI 5.1.3, ``cv <type>``), so an unchanged name is an unchanged result
    however a header spells it."""
    if "cv" not in mangled:
        return False
    names = itanium_scope_components(mangled)
    return names is not None and "{op:cv:" in names[-1]


def _encoded_form(spelling: str) -> str:
    """*spelling* in the comparison form ``demangled_params`` yields."""
    from ..model.special_member_identity import demangled_params

    return (demangled_params(f"f({spelling})") or ("",))[0]


@memoized(maxsize=4096)
def _one_type(encoded: str, old: str, new: str) -> bool:
    """Whether one spelling is the *encoded* type and the other another name
    of it, or both name the encoded template specialization."""
    if (_encoded_form(old) == encoded and _respells(new, encoded)) or (
        _encoded_form(new) == encoded and _respells(old, encoded)
    ):
        return True
    if "<" not in encoded:
        return False
    matches = {spelling_match(old, encoded), spelling_match(new, encoded)}
    return None not in matches and matches != {SpellingMatch.ALIAS}


def respelled_typedef_positions(
    mangled: str, o_types: tuple[str, ...], n_types: tuple[str, ...]
) -> frozenset[int]:
    """Positions whose spelling changed only by naming a typedef differently,
    or by leaving out template arguments that have a default.

    An Itanium mangled name encodes each parameter's *canonical* type, so for
    a pair matched under the same ``_Z`` key a position where one side spells
    exactly the encoded type and the other spells a typedef-like name is the
    same type, respelled -- the common case being a typedef replaced by what
    it names: ``size_type n`` -> ``std::size_t n`` (catalog case95), which
    header spellings alone would otherwise report as FUNC_PARAMS_CHANGED, a
    BREAKING calling-convention claim for a change the binary does not even
    contain. A template specialization is read against the encoded one
    (:mod:`abicheck.model.encoded_type_match`): one side must name the encoded template and
    neither side may contradict an argument, a qualifier or a pointer level. Only positions the mangled name itself vouches for are
    excused; ``extern "C"`` names encode no parameters and excuse nothing.
    """
    encoded = _mangled_param_types(mangled)
    if encoded is None or not (len(encoded) == len(o_types) == len(n_types)):
        return frozenset()
    return frozenset(
        i
        for i, (enc, a, b) in enumerate(zip(encoded, o_types, n_types))
        if a != b and _one_type(enc, a, b)
    )


def elided_default_templates(
    old: Iterable[Function], new: Iterable[Function]
) -> frozenset[tuple[str, ...]]:
    """The class templates that one parameter spells with different argument
    counts under the same mangled name, as scopes without inline namespaces.

    Both spellings then name one specialization, so the arguments that only
    one of them writes were defaults on the other side. That explains a larger
    argument count of an instantiation. It says nothing about a template's own
    parameter list, where the default can be gone.
    """
    after = {f.mangled: f for f in new}
    found = set()
    for before in old:
        peer = after.get(before.mangled)
        if peer is None or len(peer.params) != len(before.params):
            continue
        pairs = [
            (i, p.type, q.type)
            for i, (p, q) in enumerate(zip(before.params, peer.params))
            if p.type != q.type and "<" in p.type and "<" in q.type
        ]
        if not pairs:
            continue
        encoded = _mangled_param_types(before.mangled)
        if encoded is None or len(encoded) != len(before.params):
            continue
        for i, a, b in pairs:
            matches = {spelling_match(a, encoded[i]), spelling_match(b, encoded[i])}
            if not matches & {None, SpellingMatch.ALIAS}:
                stem = encoded[i].partition("<")[0].split()[-1]
                found.add(strip_inline_abi_namespaces(stem))
    return frozenset(found)


@memoized(maxsize=4096)
def template_like(spelling: str) -> bool:
    """Whether *spelling* names a template specialization or a user type."""
    return "<" in spelling or typedef_like(spelling)


def _positions_vouched(fact_input: Any) -> bool:
    mangled, o_types, n_types, differing = fact_input
    return set(differing) <= respelled_typedef_positions(mangled, o_types, n_types)


#: Name nominates (a parameter spelled as a user type name), structure
#: decides (the unchanged Itanium key encodes the other side's type at that
#: position). Lowering only: it can withdraw a parameter change, never
#: raise one.
TYPEDEF_RESPELLING = register_name_heuristic(
    "typedef_respelling",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    lowers_from=("FUNC_PARAMS_CHANGED", "TEMPLATE_PARAM_TYPE_CHANGED"),
    description=(
        "a parameter respelled between a typedef-like name or a template "
        "specialization and the type its unchanged Itanium mangled name "
        "encodes is the same type"
    ),
    matcher=template_like,
    confirmed_by=StructuralFact(
        "compare.typedef_respelling.encoded_by_mangled_name", _positions_vouched
    ),
    helpers=(
        _core_leaf,
        _respells,
        typedef_like,
        spelling_match,
        respelled_typedef_positions,
    ),
    vocabularies=("BUILTIN_TYPE_NAMES",),
)


def all_respelled(
    mangled: str,
    o_types: tuple[str, ...],
    n_types: tuple[str, ...],
    differing: list[int],
) -> bool:
    """Whether every *differing* position is a typedef respelling."""
    nominated = all(
        TYPEDEF_RESPELLING.matches(o_types[i]) or TYPEDEF_RESPELLING.matches(n_types[i])
        for i in differing
    )
    # Demangling costs a c++filt spawn on a cache miss: the structural fact
    # is computed only once the name has nominated every position.
    assert TYPEDEF_RESPELLING.confirmed_by is not None
    return nominated and TYPEDEF_RESPELLING.confirmed_by.holds(
        LazyFactInput(lambda: (mangled, o_types, n_types, differing))
    )
