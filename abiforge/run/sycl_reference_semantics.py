# SPDX-License-Identifier: Apache-2.0
"""Check exception guarantees on public functions that move a SYCL event."""

from __future__ import annotations

from dataclasses import replace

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

_ASSIGN = """
template <class Event>
inline void move_assign_event(Event &dest, Event &src) SPEC {
    dest = static_cast<Event &&>(src);
}
"""
_ASSIGN_REQUIRED = 'static_assert(noexcept(move_assign_event(dest, src)), "move_assign_event must be nonthrowing");'
_ASSIGN_RELAXED = 'static_assert(!noexcept(move_assign_event(dest, src)), "move_assign_event may throw");'
_ASSIGN_CLIENT = """
#include <type_traits>
void observe(sycl::event &dest, sycl::event &src) {
    static_assert(std::is_nothrow_move_assignable_v<sycl::event>);
    CLIENT_CHECK
    move_assign_event(dest, src);
}
""".replace("CLIENT_CHECK", _ASSIGN_REQUIRED)

ASSIGN_EDITS = (
    SyclHeaderEdit(
        "event_move_assignment_noexcept_removed",
        "move_assign_event",
        _ASSIGN.replace("SPEC", "noexcept"),
        _ASSIGN.replace("SPEC", "noexcept(false)"),
        _ASSIGN_CLIENT,
        ("func_noexcept_removed",),
        (_ASSIGN_REQUIRED, _ASSIGN_RELAXED),
        expected_verdict="COMPATIBLE_WITH_RISK",
        persist=True,
    ),
    SyclHeaderEdit(
        "event_move_assignment_noexcept_equivalent",
        "move_assign_event",
        _ASSIGN.replace("SPEC", "noexcept"),
        _ASSIGN.replace("SPEC", "noexcept(((true)))"),
        _ASSIGN_CLIENT,
        (),
        persist=True,
    ),
)

_EVENT_DECLARATIONS = {
    "dpcpp": "namespace sycl { inline namespace _V1 { class event; } }\n",
    "acpp": (
        "namespace hipsycl::sycl { class event; }\n"
        "namespace sycl { using hipsycl::sycl::event; }\n"
    ),
}
_EVENT_MOVE_SPECIALIZATIONS = {
    "dpcpp": "_Z10move_eventIN4sycl3_V15eventEEOT_RS3_",
    "acpp": "_Z10move_eventIN7hipsycl4sycl5eventEEOT_RS3_",
}
_CONDITIONAL_HEADER = """
template<class Event>
inline Event&& move_event(Event& event) noexcept(sizeof(Event*) CONDITION 0) {
    return static_cast<Event&&>(event);
}
extern template sycl::event&& move_event<sycl::event>(sycl::event&);
namespace { using observed_move = decltype(&::move_event<sycl::event>); }
"""


def evaluated_event_edit(family: str, *, equivalent: bool) -> SyclHeaderEdit:
    header = _EVENT_DECLARATIONS[family] + _CONDITIONAL_HEADER
    spec = "!=" if equivalent else "=="
    name = (
        "equivalent_evaluated_condition"
        if equivalent
        else "evaluated_condition_removed"
    )
    return replace(
        _edit(name, "noexcept", nonthrowing=equivalent),
        old=header.replace("CONDITION", ">"),
        new=header.replace("CONDITION", spec),
        finding_symbol=_EVENT_MOVE_SPECIALIZATIONS[family],
    )
