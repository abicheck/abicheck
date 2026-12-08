# SPDX-License-Identifier: Apache-2.0
"""Check exception guarantees on public functions that move a SYCL event."""

from __future__ import annotations

from abiforge.run.sycl_headers import SyclHeaderEdit

_HEADER = """
template <class Event>
inline Event move_event(Event &event) SPEC {
    return static_cast<Event &&>(event);
}
"""
_REQUIRED = (
    'static_assert(noexcept(move_event(event)), "move_event must be nonthrowing");'
)
_RELAXED = 'static_assert(!noexcept(move_event(event)), "move_event may throw");'
_CLIENT = """
#include <type_traits>
void observe(sycl::event &event) {
    static_assert(std::is_nothrow_move_constructible_v<sycl::event>);
    CLIENT_CHECK
    (void)move_event(event);
}
""".replace("CLIENT_CHECK", _REQUIRED)


def _edit(name: str, spec: str, *, nonthrowing: bool) -> SyclHeaderEdit:
    return SyclHeaderEdit(
        f"event_move_{name}",
        "move_event",
        _HEADER.replace("SPEC", "noexcept"),
        _HEADER.replace("SPEC", spec),
        _CLIENT,
        () if nonthrowing else ("func_noexcept_removed",),
        None if nonthrowing else (_REQUIRED, _RELAXED),
        expected_verdict="NO_CHANGE" if nonthrowing else "COMPATIBLE_WITH_RISK",
        persist=True,
    )


EDITS = (
    _edit("literal_false", "noexcept(false)", nonthrowing=False),
    _edit("parenthesized_false", "noexcept(((false)))", nonthrowing=False),
    _edit("parenthesized_zero", "noexcept((0))", nonthrowing=False),
    _edit("parenthesized_true", "noexcept(((true)))", nonthrowing=True),
    _edit(
        "equivalent_condition",
        "noexcept(noexcept(static_cast<const Event &&>(event)))",
        nonthrowing=True,
    ),
)
