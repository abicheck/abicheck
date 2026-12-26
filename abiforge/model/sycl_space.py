# SPDX-License-Identifier: Apache-2.0
"""The closed space of SYCL 2020 host-interface edits.

A public SYCL interface holds types in *slots*: a parameter, a result, a record
field. A cell of the space is one slot whose type changes from one state to
another. The space is every ordered pair of states inside a family, in every
position a library can publish, plus every change of how the first state of a
family is passed.

This module only names and spells the cells. What a cell does to a client is
measured by compilers (``run/sycl_host_slots.py``) and predicted by the Lean
model (``formal/lean/AbiLean/SyclHostSlots.lean``), so neither answer comes from
the checker.

How often each family fills a parameter of a shipped SYCL library is measured by
``run/sycl_surface_census.py`` (``receipts/sycl_surface/census.json``).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from abiforge.model.sycl_wider_families import (
    NOT_CLASSES,
    WIDER_FAMILIES,
    WIDER_INCLUDES,
    WIDER_UNCOPYABLE,
)

_AS = "sycl::access::address_space::"
_DECORATED = "sycl::access::decorated::"
_MODE = "sycl::access_mode::"


def _multi_ptr(element: str, space: str, decorated: str = "yes") -> str:
    return f"sycl::multi_ptr<{element}, {_AS}{space}_space, {_DECORATED}{decorated}>"


def _atomic_ref(element: str, order: str, scope: str, space: str = "") -> str:
    tail = f", {_AS}{space}_space" if space else ""
    return (
        f"sycl::atomic_ref<{element}, sycl::memory_order::{order}, "
        f"sycl::memory_scope::{scope}{tail}>"
    )


def _enums(*names: str) -> tuple[str, ...]:
    return tuple(f"sycl::{name}" for name in names)


#: Each family's states. The first is the one a library most often publishes.
#: Two spellings of one type are both listed: respelling must stay silent.
FAMILIES: dict[str, tuple[str, ...]] = {
    "runtime": _enums(
        "queue",
        "device",
        "context",
        "event",
        "handler",
        "platform",
        "kernel",
        "kernel_id",
        "property_list",
        "exception_list",
        "async_handler",
        "stream",
        "kernel_handler",
        "interop_handle",
    ),
    "usm": (
        "float *",
        "const float *",
        "double *",
        "void *",
        "const void *",
        "float *const *",
        "float **",
    ),
    "dependencies": (
        "std::vector<sycl::event>",
        "sycl::event",
        "sycl::span<sycl::event>",
        "sycl::span<const sycl::event>",
        "std::vector<sycl::device>",
    ),
    "buffer": (
        "sycl::buffer<float, 1>",
        "sycl::buffer<float>",
        "sycl::buffer<float, 1, sycl::buffer_allocator<float>>",
        "sycl::buffer<float, 2>",
        "sycl::buffer<double, 1>",
        "sycl::buffer<const float, 1>",
        "sycl::buffer<sycl::half, 1>",
    ),
    "span": (
        "sycl::span<float>",
        "sycl::span<const float>",
        "sycl::span<float, 4>",
        "sycl::span<double>",
    ),
    "element": (
        "sycl::half",
        "sycl::ext::oneapi::bfloat16",
        "float",
        "double",
        "std::complex<float>",
    ),
    "accessor": (
        "sycl::accessor<float>",
        f"sycl::accessor<float, 1, {_MODE}read_write>",
        f"sycl::accessor<float, 1, {_MODE}read_write, sycl::target::device>",
        "sycl::accessor<float, 2>",
        f"sycl::accessor<const float, 1, {_MODE}read>",
        f"sycl::accessor<float, 1, {_MODE}read>",
        f"sycl::accessor<float, 1, {_MODE}write>",
        "sycl::accessor<double>",
        f"sycl::accessor<float, 1, {_MODE}read_write, sycl::target::host_task>",
    ),
    "host_accessor": (
        "sycl::host_accessor<float>",
        "sycl::host_accessor<float, 1>",
        "sycl::host_accessor<float, 2>",
        f"sycl::host_accessor<const float, 1, {_MODE}read>",
        f"sycl::host_accessor<float, 1, {_MODE}read>",
    ),
    "local_accessor": (
        "sycl::local_accessor<float>",
        "sycl::local_accessor<float, 1>",
        "sycl::local_accessor<float, 2>",
        "sycl::local_accessor<const float>",
        "sycl::local_accessor<int>",
    ),
    "index": (
        "sycl::range<1>",
        "sycl::range<2>",
        "sycl::range<3>",
        "sycl::id<1>",
        "sycl::id<2>",
        "sycl::nd_range<1>",
        "sycl::nd_range<2>",
        "sycl::item<1>",
        "sycl::item<1, false>",
        "sycl::nd_item<1>",
        "sycl::h_item<1>",
        "sycl::group<1>",
        "sycl::sub_group",
        "std::size_t",
    ),
    "vector": (
        "sycl::vec<float, 4>",
        "sycl::float4",
        "sycl::vec<float, 8>",
        "sycl::vec<float, 3>",
        "sycl::vec<double, 4>",
        "sycl::vec<float, 1>",
        "sycl::marray<float, 4>",
        "sycl::marray<float, 8>",
        "sycl::marray<float, 3>",
    ),
    "multi_ptr": (
        _multi_ptr("float", "global"),
        f"sycl::global_ptr<float, {_DECORATED}yes>",
        _multi_ptr("float", "global", "no"),
        _multi_ptr("const float", "global"),
        _multi_ptr("float", "local"),
        _multi_ptr("float", "private"),
        _multi_ptr("float", "generic"),
    ),
    "enumeration": _enums(
        "usm::alloc",
        "backend",
        "aspect",
        "memory_order",
        "memory_scope",
        "access_mode",
        "target",
        "bundle_state",
        "info::device_type",
        "addressing_mode",
        "info::event_command_status",
        "info::partition_property",
        "info::partition_affinity_domain",
        "info::local_mem_type",
        "info::fp_config",
        "ext::oneapi::peer_access",
    ),
    "bundle": _enums(
        "kernel_bundle<sycl::bundle_state::executable>",
        "kernel_bundle<sycl::bundle_state::input>",
        "kernel_bundle<sycl::bundle_state::object>",
        "device_image<sycl::bundle_state::executable>",
        "device_image<sycl::bundle_state::input>",
    ),
    "allocator": _enums(
        "usm_allocator<float, sycl::usm::alloc::shared>",
        "usm_allocator<float, sycl::usm::alloc::host>",
        "usm_allocator<double, sycl::usm::alloc::shared>",
        "usm_allocator<float, sycl::usm::alloc::shared, 64>",
    ),
    "atomic_ref": (
        _atomic_ref("int", "relaxed", "device"),
        _atomic_ref("int", "acq_rel", "device"),
        _atomic_ref("int", "relaxed", "work_group"),
        _atomic_ref("int", "relaxed", "device", "global"),
        _atomic_ref("long", "relaxed", "device"),
    ),
    "image": _enums(
        "unsampled_image<1>",
        "unsampled_image<2>",
        "sampled_image<2>",
        "image_sampler",
        "sampler",
        "unsampled_image_accessor<sycl::float4, 2, sycl::access_mode::read>",
        "sampled_image_accessor<sycl::float4, 2>",
        "host_unsampled_image_accessor<sycl::float4, 2, sycl::access_mode::read>",
        "host_sampled_image_accessor<sycl::float4, 2>",
    ),
    "device_data": (
        "sycl::specialization_id<int>",
        "sycl::specialization_id<long>",
        "sycl::ext::oneapi::experimental::device_global<int>",
        "sycl::ext::oneapi::experimental::device_global<long>",
    ),
    **WIDER_FAMILIES,
}

#: How a slot passes its type. ``*`` after a type is a pointer to it.
TRANSPORTS: dict[str, str] = {
    "value": "{}",
    "lvalue": "{} &",
    "const_lvalue": "{} const &",
    "rvalue": "{} &&",
    "pointer": "{} *",
    "const_pointer": "{} const *",
}

#: States that cannot be copied, so no function takes or returns them by value.
_UNCOPYABLE = ("sycl::handler", "sycl::specialization_id<", *WIDER_UNCOPYABLE)
_SCALARS = frozenset({"float", "double", "std::size_t"}) | NOT_CLASSES


def copyable(state: str) -> bool:
    return not state.startswith(_UNCOPYABLE)


def is_class(state: str) -> bool:
    """Whether another record can derive from *state*."""
    return (
        state not in FAMILIES["enumeration"]
        and state not in _SCALARS
        and not state.endswith("*")
    )


@dataclass(frozen=True)
class Position:
    """Where a published interface holds the type.

    ``declaration`` is the header text and ``definition`` the library's, both
    inside the cell's namespace. ``held`` is the transport of the type there.
    """

    name: str
    declaration: str
    definition: str = ""
    by_value: bool = False
    needs_class: bool = False
    #: A header that the position's own text needs.
    include: str = ""

    def admits(self, *states: str) -> bool:
        return all(
            (not self.by_value or copyable(state))
            and (not self.needs_class or is_class(state))
            for state in states
        )


#: The slot named ``parameter`` also carries the transport edits.
POSITIONS: tuple[Position, ...] = (
    Position(
        "parameter",
        "void take({const_lvalue} slot);",
        "void take({const_lvalue}) {{}}",
    ),
    Position("result", "{value} make();", "{value} make() {{ throw 0; }}", True),
    Position(
        "constructor",
        "struct Api {{ explicit Api({const_lvalue} slot); }};",
        "Api::Api({const_lvalue}) {{}}",
    ),
    Position(
        "method",
        "struct Api {{ void take({const_lvalue} slot); }};",
        "void Api::take({const_lvalue}) {{}}",
    ),
    Position(
        "virtual_method",
        "struct Api {{ virtual void take({const_lvalue} slot); }};",
        "void Api::take({const_lvalue}) {{}}",
    ),
    Position(
        "field",
        "struct Slot {{ char lead; {value} slot; int tail; }};\nvoid take(Slot *slot);",
        "void take(Slot *) {{}}",
    ),
    Position(
        "base",
        "struct Slot : {value} {{ int tail; }};\nvoid take(Slot *slot);",
        "void take(Slot *) {{}}",
        needs_class=True,
    ),
    Position("variable", "extern {pointer}slot;", "{pointer}slot = nullptr;"),
    Position(
        "template_argument",
        "void take(const ::Box<{value}> &slot);",
        "void take(const ::Box<{value}> &) {{}}",
    ),
    Position(
        "callback",
        "void take(void (*slot)({const_lvalue}));",
        "void take(void (*)({const_lvalue})) {{}}",
    ),
    Position("inline_function", "inline void take({const_lvalue} slot) {{}}"),
    Position("alias", "using Slot = {value};"),
    Position(
        "reference_result",
        "{const_lvalue} get();",
        "{const_lvalue} get() {{ throw 0; }}",
    ),
    Position("pointer_result", "{pointer} get();", "{pointer} get() {{ throw 0; }}"),
    Position(
        "static_member",
        "struct Api {{ static {pointer}slot; }};",
        "{pointer}Api::slot = nullptr;",
    ),
    Position(
        "const_method",
        "struct Api {{ void take({const_lvalue} slot) const; }};",
        "void Api::take({const_lvalue}) const {{}}",
    ),
    Position(
        "operator",
        "struct Api {{ Api &operator<<({const_lvalue} slot); }};",
        "Api &Api::operator<<({const_lvalue}) {{ return *this; }}",
    ),
    Position(
        "conversion_operator",
        "struct Api {{ explicit operator {value}() const; }};",
        "Api::operator {value}() const {{ throw 0; }}",
        by_value=True,
    ),
    Position(
        "template_instance",
        "template <class T> void take(T const &slot);\n"
        "extern template void take<{value}>({const_lvalue});",
        "template <class T> void take(T const &) {{}}\n"
        "template void take<{value}>({const_lvalue});",
    ),
    Position(
        "function_object",
        "void take(const std::function<void({const_lvalue})> &slot);",
        "void take(const std::function<void({const_lvalue})> &) {{}}",
        include="functional",
    ),
    Position(
        "array_field",
        "struct Slot {{ {value} slot[2]; int tail; }};\nvoid take(Slot *slot);",
        "void take(Slot *) {{}}",
    ),
    Position(
        "bitfield_neighbour",
        "struct Slot {{ unsigned lead : 3; {value} slot; unsigned tail : 5; }};\n"
        "void take(Slot *slot);",
        "void take(Slot *) {{}}",
    ),
    Position(
        "pointer_field",
        "struct Slot {{ {pointer}slot; int tail; }};\nvoid take(Slot *slot);",
        "void take(Slot *) {{}}",
    ),
)
POSITION_BY_NAME = {position.name: position for position in POSITIONS}


@dataclass(frozen=True)
class Cell:
    """One edit: *position* holds ``old`` in the old release, ``new`` in the new.

    A transport edit keeps the state and changes ``transports``; any other
    edit has equal transports, which the position's own text applies.
    """

    family: str
    position: str
    old: str
    new: str
    transports: tuple[str, str] = ("", "")

    @property
    def name(self) -> str:
        """A C++ identifier naming the cell's namespace, stable across runs.

        It ends in a letter: a mangled name puts the next component's length
        right after it.
        """
        middle = "_".join(t for t in self.transports if t) or self.position
        old, new = self.states
        return f"{self.family}_{middle}_{old}to{new}_cell"

    @property
    def states(self) -> tuple[int, int]:
        """The two states' places in the family."""
        states = FAMILIES[self.family]
        return states.index(self.old), states.index(self.new)

    def slot(self, side: int) -> str:
        """The type of the slot on *side* (0 old, 1 new), as the client meets it."""
        state = (self.old, self.new)[side]
        transport = self.transports[side] or "value"
        return TRANSPORTS[transport].format(state)

    def _text(self, template: str, side: int) -> str:
        state = (self.old, self.new)[side]
        spelled = {name: form.format(state) for name, form in TRANSPORTS.items()}
        if transport := self.transports[side]:
            spelled["const_lvalue"] = spelled[transport]
        return f"namespace {self.name} {{\n{template.format(**spelled)}\n}}\n"

    def declaration(self, side: int) -> str:
        return self._text(POSITION_BY_NAME[self.position].declaration, side)

    def definition(self, side: int) -> str:
        template = POSITION_BY_NAME[self.position].definition
        return self._text(template, side) if template else ""


def cells(families: tuple[str, ...] = tuple(FAMILIES)) -> Iterator[Cell]:
    """Every cell of *families*, in a fixed order."""
    for family in families:
        states = FAMILIES[family]
        for position in POSITIONS:
            for old in states:
                for new in states:
                    if old != new and position.admits(old, new):
                        yield Cell(family, position.name, old, new)
        for before in TRANSPORTS:
            for after in TRANSPORTS:
                if before != after and (
                    copyable(states[0]) or "value" not in (before, after)
                ):
                    yield Cell(
                        family, "parameter", states[0], states[0], (before, after)
                    )


#: The further headers a family's spellings need. A standard library header is
#: larger than a whole family, so no family includes one it does not use.
INCLUDES = {
    "runtime": ("sycl/async_handler.hpp",),
    "dependencies": ("vector",),
    "element": ("complex",),
    **WIDER_INCLUDES,
}


def header(chosen: list[Cell], side: int) -> str:
    families = dict.fromkeys(cell.family for cell in chosen)
    includes = ["cstddef", "sycl/sycl.hpp"]
    includes += [name for family in families for name in INCLUDES.get(family, ())]
    used = dict.fromkeys(POSITION_BY_NAME[cell.position].include for cell in chosen)
    includes = list(dict.fromkeys([*includes, *filter(None, used)]))
    return (
        "#pragma once\n"
        + "".join(f"#include <{name}>\n" for name in includes)
        + "template <class T> struct Box;\n"
        + "".join(cell.declaration(side) for cell in chosen)
    )


def source(chosen: list[Cell], side: int) -> str:
    return '#include "api.h"\n' + "".join(cell.definition(side) for cell in chosen)
