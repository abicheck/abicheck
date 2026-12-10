"""C record edits whose DWARF layout facts can be checked independently of headers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DebugLayoutContract:
    name: str
    old: str
    new: str
    dwarf_kind: str
    header_kind: str
    entity: str


CASES = (
    DebugLayoutContract(
        "record_stride",
        "char bytes[4];",
        "char bytes[12];",
        "STRUCT_SIZE_CHANGED",
        "TYPE_SIZE_CHANGED",
        "Packet",
    ),
    DebugLayoutContract(
        "record_alignment",
        "_Alignas(8) char data[32];",
        "_Alignas(16) char data[32];",
        "STRUCT_ALIGNMENT_CHANGED",
        "TYPE_ALIGNMENT_CHANGED",
        "Packet",
    ),
    DebugLayoutContract(
        "member_offset",
        "int tag, flags;",
        "int flags, tag;",
        "STRUCT_FIELD_OFFSET_CHANGED",
        "TYPE_FIELD_OFFSET_CHANGED",
        "Packet::flags",
    ),
    DebugLayoutContract(
        "member_withdrawn",
        "int tag, flags;",
        "int tag;",
        "STRUCT_FIELD_REMOVED",
        "TYPE_FIELD_REMOVED",
        "Packet::flags",
    ),
    DebugLayoutContract(
        "member_precision",
        "float value;",
        "double value;",
        "STRUCT_FIELD_TYPE_CHANGED",
        "TYPE_FIELD_TYPE_CHANGED",
        "Packet::value",
    ),
)


def public_template_parameter_header(*, grow: bool, partial: bool = False) -> str:
    """An exported value and an opaque pointer use distinct re-exported templates."""
    member = "int extra;" if grow else ""
    if partial:
        return f"""
namespace api::detail {{
template<class T> struct Port {{}};
template<class T> struct Tuple {{}};
template<template<class> class P, class T> struct Value;
template<template<class> class P, class T>
struct Value<P, Tuple<T>> {{ int payload[2]; {member} }};
template<template<class> class P, class T> struct Opaque;
template<template<class> class P, class T>
struct Opaque<P, Tuple<T>> {{ int payload[2]; {member} }};
}}
using Public = api::detail::Value<api::detail::Port, api::detail::Tuple<int>>;
using Indirect = api::detail::Opaque<api::detail::Port, api::detail::Tuple<int>>*;
extern "C" unsigned value_size(Public value);
extern "C" unsigned opaque_size(Indirect value);
"""
    return f"""
namespace api {{
namespace detail {{
template<unsigned N> struct Value {{ int payload[N]; {member} }};
template<unsigned N> struct Opaque {{ int payload[N]; {member} }};
}}
using detail::Value;
using detail::Opaque;
}}
using Public = api::Value<2>;
using Indirect = api::Opaque<2>*;
extern "C" unsigned value_size(Public value);
extern "C" unsigned opaque_size(Indirect value);
"""


PUBLIC_TEMPLATE_PARAMETER_PROVIDER = """
#include "api.hpp"
unsigned value_size(Public value) { return sizeof(value); }
unsigned opaque_size(Indirect value) { return sizeof(*value); }
"""

PUBLIC_TEMPLATE_PARAMETER_CLIENT = """
#include "api.hpp"
static_assert(sizeof(Public) == 2 * sizeof(int), "frozen value layout");
"""


def public_record_reexport_header(*, remove: bool) -> str:
    """Two same-leaf templates with only one publicly imported declaration."""
    member = "" if remove else "T tracked;"
    return f"""
namespace sample {{
namespace detail {{ template<class T> struct Record {{ T retained; {member} }}; }}
namespace impl {{ template<class T> struct Record {{ T retained; {member} }}; }}
using detail::Record;
}}
"""


PUBLIC_RECORD_REEXPORT_CLIENT = """
#include "api.hpp"
int field(sample::Record<int> value) { return value.tracked; }
"""


def selected_template_base_header(
    *,
    remove: bool,
    use_default: bool,
    include_witness: bool = True,
    reject_sample: bool = False,
) -> str:
    """Force one public template instance to select a partial base pattern."""
    tracked = "" if remove else "T tracked;"
    flag = " = Mode<true>" if use_default else ""
    base = "Base<T, N>" if use_default else "Base<T, N, Mode<true>>"
    alias = "using BaseAlias = Base<T, N>;" if use_default else ""
    constraint = (
        'static_assert(N != 2, "unsupported dimension");' if reject_sample else ""
    )
    witness = (
        "static_assert(sizeof(sample::Range<int, 2>) > 0);" if include_witness else ""
    )
    return f"""
namespace sample {{
namespace detail {{
template<bool Enabled> struct Mode {{}};
template<class T, unsigned N, class Flag{flag}> struct Base;
template<class T, unsigned N> struct Base<T, N, Mode<true>> {{
    T retained[N];
    {tracked}
}};
template<class T, unsigned N> struct Base<T, N, Mode<false>> {{
    T retained[N];
    {tracked}
}};
template<class T, unsigned N> struct Range : {base} {{
    {alias}
    {constraint}
}};
}}
using detail::Range;
}}
{witness}
"""


SELECTED_TEMPLATE_BASE_CLIENT = """
#include "api.hpp"
static_assert(sizeof(sample::Range<int, 2>) == 3 * sizeof(int), "frozen base layout");
"""
