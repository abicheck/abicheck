"""The denominator of the API variants: which instances of a class are run.

Every edit class gets rows of two kinds. *Basis* rows carry its representative
edit through the scopes and the standards. *Operand* rows, for a class that
names a type, vary the type, its place, its spelling, the scope and the
standard together. Rows are chosen so that every value of every factor appears
(strength one), and for a class many libraries edit, every pair of values
(strength two). ``abiforge.model.api_variants.rules`` states what does not
exist and why.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import cache
from itertools import combinations, product

from abiforge.model.api_variants import instantiation, rules
from abiforge.model.api_variants.callables import (
    ctor_pair,
    friend_pair,
    function_pair,
    inline_pair,
    method_pair,
    operator_pair,
)
from abiforge.model.api_variants.carried import basis, c_only, carried_pair, since
from abiforge.model.api_variants.conversions import pair as conversion_pair
from abiforge.model.api_variants.core import Instance, Pair, Render
from abiforge.model.api_variants.ctor_contract import pair as contract_pair
from abiforge.model.api_variants.ctor_init import pair as init_pair
from abiforge.model.api_variants.macros import macro_pair
from abiforge.model.api_variants.objects import (
    callback_pair,
    object_pair,
    typedef_pair,
)
from abiforge.model.api_variants.record_names import pair as names_pair
from abiforge.model.api_variants.record_triviality import pair as triviality_pair
from abiforge.model.api_variants.records import struct_pair, union_pair
from abiforge.model.api_variants.types import CXX, C

#: Libraries (plus one) from which a class gets every pair of values: a
#: sixth of the 198 the survey counts.
PAIRWISE_FROM = 33

_SCHEMA: dict[str, Render] = {
    "struct": struct_pair,
    "union": union_pair,
    "function": function_pair,
    "method": method_pair,
    "special_member": ctor_pair,
    "variable": object_pair,
    "static_member": object_pair,
    "typedef": typedef_pair,
    "callback": callback_pair,
    "inline_function": inline_pair,
    "operator_function": operator_pair,
    "hidden_friend": friend_pair,
    "header_constant": macro_pair,
}
Row = tuple[str, ...]


Check = tuple[tuple[str, ...], Callable[[Mapping[str, str]], bool]]


def cover(
    domain: Mapping[str, tuple[str, ...]], checks: Sequence[Check], strength: int
) -> list[Row]:
    """Rows of *domain* that hold every combination of *strength* values some
    valid row holds; a row is valid when every check accepts it. Greedy and
    deterministic: each row starts from the first combination still missing
    and takes, factor by factor, the value that adds most."""
    names = tuple(domain)
    groups = tuple(combinations(names, min(strength, len(names))))
    missing = dict.fromkeys(
        (group, values)
        for group in groups
        for values in product(*(domain[n] for n in group))
    )
    used = {n: dict.fromkeys(domain[n], 0) for n in names}
    rows: list[Row] = []

    def valid(chosen: Mapping[str, str], last: str) -> bool:
        return all(
            check(chosen)
            for needs, check in checks
            if last in needs and all(n in chosen for n in needs)
        )

    def gain(name: str, value: str, chosen: Mapping[str, str]) -> int:
        if strength == 1:
            return ((name,), (value,)) in missing
        at = names.index(name)
        return sum(
            (
                ((n, name), (v, value))
                if names.index(n) < at
                else ((name, n), (value, v))
            )
            in missing
            for n, v in chosen.items()
        )

    def complete(chosen: dict[str, str]) -> dict[str, str] | None:
        """*chosen* with a value for every factor, or ``None``."""
        free = next((n for n in names if n not in chosen), None)
        if free is None:
            return chosen
        for value in sorted(
            domain[free], key=lambda v: (-gain(free, v, chosen), used[free][v])
        ):
            more = {**chosen, free: value}
            if valid(more, free) and (found := complete(more)):
                return found
        return None

    while missing:
        group, values = next(iter(missing))
        start = dict(zip(group, values))
        row = complete(start) if all(valid(start, n) for n in group) else None
        if row is None:
            del missing[group, values]
            continue
        rows.append(tuple(row[n] for n in names))
        for name in names:
            used[name][row[name]] += 1
        for g in groups:
            missing.pop((g, tuple(row[n] for n in g)), None)
    return rows


def _instance(cls: str, chosen: Mapping[str, str]) -> Instance:
    kind = chosen.get("type", "int")
    return Instance(cls, new_type=rules.new_type(cls, kind), **chosen)


def _check(cls: str, needs: tuple[str, ...], rule: Callable[[Instance], str]) -> Check:
    known: dict[Row, bool] = {}

    def accepts(chosen: Mapping[str, str]) -> bool:
        key = tuple(chosen[n] for n in needs)
        if key not in known:
            known[key] = not rule(_instance(cls, dict(zip(needs, key))))
        return known[key]

    return needs, accepts


@cache
def operand_rows(cls: str, strength: int) -> tuple[Instance, ...]:
    domain = rules.domain(cls)
    checks = [_check(cls, needs, rule) for needs, rule in rules.RULES]
    rows = cover(domain, checks, strength)
    return tuple(_instance(cls, dict(zip(domain, r))) for r in rows)


#: Constructs whose declarations a scope can hold, beside the global one.
_NO_SCOPE = {
    "header_constant": "[cpp.replace]: the preprocessor knows no scope",
}


def basis_rows(cls: str, strength: int) -> tuple[Instance, ...]:
    """The representative edit in each scope and standard."""
    construct = cls.split("/")[0]
    contexts: tuple[str, ...] = ("global", "namespace", "inline_namespace")
    if construct in _NO_SCOPE:
        contexts = ("global",)
    stds: tuple[str, ...] = CXX
    if cls in basis():
        stds = CXX[CXX.index(since(cls)) :]
        if basis()[cls][0].lang == "c":
            stds = C if c_only(cls) else (*CXX, *C)
            # A header C can read has one scope, in C++ too.
            contexts = ("global",)

    rows = cover({"context": contexts, "std": stds}, (), strength)
    name = basis()[cls][1].name if cls in basis() else "-"
    return tuple(Instance(cls, new_type=name, context=c, std=s) for c, s in rows)


def strength_of(cls: str) -> int:
    from abiforge.goal import weights

    return 2 if weights()[cls] >= PAIRWISE_FROM else 1


def instances(cls: str) -> tuple[Instance, ...]:
    """Every scheduled instance of *cls*, written or not."""
    strength = strength_of(cls)
    rows = basis_rows(cls, strength)
    if rules.has_operand(cls):
        rows += operand_rows(cls, strength)
    return rows


def renderer(inst: Instance) -> Render | None:
    """Who writes *inst*, or ``None`` when no generator does yet."""
    if inst.type == "-":
        return carried_pair if inst.cls in basis() else None
    if inst.cls in ("struct/member_access_change", "struct/pointee_rename"):
        return names_pair
    if inst.cls == "struct/record_triviality_change":
        return triviality_pair
    if inst.construct == "template" and inst.edit in instantiation.EDITS:
        return None if inst.is_c or inst.context == "extern_c" else instantiation.pair
    if inst.construct == "special_member":
        if inst.edit in ("ctor_defaulted", "initializer_list_ctor_added"):
            return init_pair
        if inst.edit in ("ctor_access_narrowed", "ctor_noexcept_change"):
            return contract_pair
        if inst.edit.startswith("conversion_") and rules.is_typed(inst.cls):
            return conversion_pair
    return _SCHEMA[inst.construct] if rules.is_typed(inst.cls) else None


def render(inst: Instance) -> Pair:
    found = renderer(inst)
    if found is None:
        raise LookupError(f"no generator writes {inst.key}")
    return found(inst)
