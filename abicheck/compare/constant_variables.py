# SPDX-License-Identifier: Apache-2.0
"""A variable that a constant expression may no longer read.

``constexpr double d`` that became ``const double d`` keeps its type, value and
symbol, and ``constexpr double e = d;`` stops compiling. A ``const`` variable
of integral or enumeration type stays usable ([expr.const]).
"""

from __future__ import annotations

from collections.abc import Container, Iterator, Mapping
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_contract_evidence import public_reachability

if TYPE_CHECKING:
    from ..model.change import Change

__all__ = ["constant_expression_losses", "lost_constant_expression"]

_INTEGRAL = frozenset(
    "bool char short int long signed unsigned wchar_t char8_t char16_t char32_t "
    "__int128".split()
)


def lost_constant_expression(
    before: str | None, after: str | None, enums: Container[str]
) -> bool:
    """Whether the ``CONSTANT_VARIABLE`` rows of two declarations of a variable
    prove that only the old one is usable in a constant expression."""
    if before != "constexpr" or after is None or after == before:
        return False
    named = after.removeprefix("const ")
    return named not in enums and not (named and _INTEGRAL.issuperset(named.split()))


def constant_expression_losses(
    before: Mapping[str, str], after: Mapping[str, str], enums: Container[str]
) -> Iterator[Change]:
    for name in sorted(before.keys() & after.keys()):
        if lost_constant_expression(before[name], after[name], enums):
            yield make_change(
                ChangeKind.CONSTANT_CHANGED,
                symbol=name,
                name=name,
                description=(
                    f"{name} is no longer constexpr, so a constant expression "
                    "cannot read it"
                ),
                old_value="constexpr",
                new_value=after[name].strip(),
                **public_reachability(True),
            )
