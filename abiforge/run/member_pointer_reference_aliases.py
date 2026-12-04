"""Compare compiler-equivalent spellings of member-pointer references."""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from enum import IntEnum
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from abiforge.checkers.abicheck import CHECKER
from abiforge.run.member_pointer_base_adjustment import STANDARDS, observe_client
from abiforge.run.single_factors import inspect, run
from abiforge.run.toolchains import resolve_driver

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

TABLE = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/pack_index_array_returns.csv"
)


class Spelling(IntEnum):
    PARAMETER_ALIAS = 0
    MEMBER_POINTER_ALIAS = 1
    DIRECT = 2


class Release(NamedTuple):
    field: bool
    method: bool
    spelling: Spelling = Spelling.PARAMETER_ALIAS


def bound_shape(release: Release) -> str:
    return ("[2]" if release.field else "[]") + ("[3]" if release.method else "")


def inner_argument_type(release: Release) -> str:
    types = (
        ("const element::Record *", "const element::Record &"),
        ("const element::Record &&", "element::Record"),
    )
    return types[release.field][release.method]


def callback_type(release: Release) -> str:
    arg = "long" if release.field else "int"
    return f"int (*)({arg}, bool, const element::Record &)" + (
        " noexcept" if release.method else ""
    )


def callback_factory_type(release: Release) -> str:
    arg = "long" if release.field else "int"
    return (
        "int (*(api::D::*const &)(int (*)(int) noexcept) const & noexcept)"
        f"(const element::Record &, {arg})" + (" noexcept" if release.method else "")
    )


def callback_reference_factory_type(release: Release) -> str:
    category = "&&" if release.field else "&"
    return (
        f"int ({category}(api::D::*const &)() const & noexcept)"
        "(const element::Record &, int)" + (" noexcept" if release.method else "")
    )


def callback_reference_argument_type(release: Release) -> str:
    category = "&&" if release.field else "&"
    spec = " noexcept" if release.method else ""
    return (
        f"int (api::D::*const &)(int, int ({category})(const element::Record &, int)"
        f"{spec}, int) const & noexcept"
    )


def callback_transport_type(release: Release) -> str:
    transport = "const &" if release.field else ""
    spec = " noexcept" if release.method else ""
    return (
        f"int (api::D::*{transport})(int, int (&)(const element::Record &, int)"
        f"{spec}, int) const & noexcept"
    )


def expected_types(release: Release) -> dict[str, str]:
    field = "long" if release.field else "int"
    owner = "control::D" if release.method else "api::D"
    category = "&&" if release.method else "&"
    spec = " noexcept" if release.method else ""
    extent = 3 if release.method else 2
    matrix = "[3][2]" if release.method else "[2][3]"
    rank = "[2][3]" if release.method else "[6]"
    elements = "control" if release.field else "element"
    arguments = "control" if release.method else "element"
    result_indirection = "&&" if release.method else "*"
    return {
        "read_field": f"{field} api::D::*const &",
        "invoke_owner": f"int ({owner}::*const &)(int) const",
        "read_category": f"int api::D::*{category}",
        "invoke_exception": f"int (api::D::*&&)() const {category}{spec}",
        "read_array": f"{field} (api::D::*const &)[{extent}]",
        "read_matrix": f"int (api::D::*&&){matrix}",
        "read_rank": f"int (api::D::*const &){rank}",
        "read_array_owner": f"int ({owner}::*&)[2]",
        "read_bound": f"int (api::D::*const &){bound_shape(release)}",
        "read_named_record": f"const {elements}::Record (api::D::*const &)[{extent}]",
        "read_named_enum": f"{elements}::Code (api::D::*&&)[{extent}]",
        "read_named_scalar": f"const {elements}::Record api::D::*const &",
        "invoke_named": (
            f"{elements}::Record (api::D::*const &)"
            f"(int, {arguments}::Code, element::Record) const & noexcept"
        ),
        "invoke_inner_argument": (
            f"const element::Record &(api::D::*const &)({inner_argument_type(release)}) const & noexcept"
        ),
        "invoke_inner_result": (
            f"const {elements}::Record {result_indirection}(api::D::*&&)"
            "(const element::Record &) const & noexcept"
        ),
        "invoke_callback": (
            f"int (api::D::*const &)(int, {callback_type(release)}, int) const & noexcept"
        ),
        "invoke_callback_factory": callback_factory_type(release),
        "invoke_callback_reference": callback_reference_factory_type(release),
        "invoke_callback_reference_argument": callback_reference_argument_type(release),
        "invoke_callback_transport": callback_transport_type(release),
        "read_named_array_value": f"const {elements}::Record (api::D::*)[{extent}]",
        "read_named_scalar_value": f"const {elements}::Record {owner}::*",
        "read_named_scalar_indirect": f"const {elements}::Record {owner}::*const *",
    }


def build(
    root: Path, cc: str, standard: str, backend: str, release: Release
) -> AbiSnapshot:
    root.mkdir()
    field = "long" if release.field else "int"
    owner = "::control::D" if release.method else "D"
    category = "&&" if release.method else "&"
    spec = " noexcept" if release.method else ""
    extent = 3 if release.method else 2
    matrix = "[3][2]" if release.method else "[2][3]"
    rank = "[2][3]" if release.method else "[6]"
    rank_index = "[1][1]" if release.method else "[4]"
    elements = "control" if release.field else "element"
    arguments = "control" if release.method else "element"
    result_indirection = "&&" if release.method else "*"
    inner_argument = inner_argument_type(release)
    pointer_argument = inner_argument.endswith("*")
    callback_input = "long" if release.field else "int"
    callback_value = "8589934609L" if release.field else "17"
    callback_nothrow = "true" if release.method else "false"
    callback_reference = "&&" if release.field else "&"
    transport = " const&" if release.field else ""
    params = {
        "read_field": ("Field const&", "FieldArgument"),
        "invoke_owner": ("Method const&", "OwnerArgument"),
        "read_category": (f"BaseField{category}", "CategoryArgument"),
        "invoke_exception": ("ExceptionMethod&&", "ExceptionArgument"),
        "read_array": ("Array const&", "ArrayArgument"),
        "read_matrix": ("Matrix&&", "MatrixArgument"),
        "read_rank": ("Rank const&", "RankArgument"),
        "read_array_owner": ("OwnerArray&", "ArrayOwnerArgument"),
        "read_bound": ("Bound const&", "BoundArgument"),
        "read_named_record": ("NamedRecord const&", "NamedRecordArgument"),
        "read_named_enum": ("NamedCode&&", "NamedCodeArgument"),
        "read_named_scalar": ("Scalar const&", "ScalarArgument"),
        "invoke_named": ("NamedMethod const&", "NamedMethodArgument"),
        "invoke_inner_argument": ("InnerMethod const&", "InnerMethodArgument"),
        "invoke_inner_result": ("ResultMethod&&", "ResultMethodArgument"),
        "invoke_callback": ("CallbackMethod const&", "CallbackMethodArgument"),
        "invoke_callback_factory": (
            "CallbackFactory const&",
            "CallbackFactoryArgument",
        ),
        "invoke_callback_reference": (
            "CallbackReferenceFactory const&",
            "CallbackReferenceArgument",
        ),
        "invoke_callback_reference_argument": (
            "ReferenceCallbackMethod const&",
            "ReferenceCallbackMethodArgument",
        ),
        "invoke_callback_transport": (
            f"TransportMethod{transport}",
            "TransportArgument",
        ),
        "read_named_array_value": ("NamedRecord", "NamedArrayValueArgument"),
        "read_named_scalar_value": ("NamedScalarValue", "NamedScalarValueArgument"),
        "read_named_scalar_indirect": (
            "NamedScalarValue const*",
            "NamedScalarIndirectArgument",
        ),
    }
    aliases = {fn: f"api::{whole_alias}" for fn, (_, whole_alias) in params.items()}
    public = aliases
    if release.spelling is Spelling.MEMBER_POINTER_ALIAS:
        public = {fn: f"api::{referent}" for fn, (referent, _) in params.items()}
    elif release.spelling is Spelling.DIRECT:
        types = expected_types(release)
        public = {
            fn: type_.replace("api::", "::api::")
            .replace("control::", "::control::")
            .replace("element::", "::element::")
            for fn, type_ in types.items()
        }
        # A second leading :: would attach to the preceding nominal leaf.
        public["read_named_scalar"] = types["read_named_scalar"]
        public["read_named_scalar_value"] = types["read_named_scalar_value"] + "const"
        public["read_named_scalar_indirect"] = (
            types["read_named_scalar_indirect"] + "const"
        )
        public["invoke_named"] = public["invoke_named"].replace(
            "::Code,", "::Code const,"
        )
        if pointer_argument:
            public["invoke_inner_argument"] = public["invoke_inner_argument"].replace(
                " *)", " *const)"
            )
        public["invoke_callback"] = public["invoke_callback"].replace(
            callback_type(release).replace("element::", "::element::"),
            f"int (*const)({callback_input}, bool, const ::element::Record &) noexcept({callback_nothrow})",
        )
        if not release.field:
            public["invoke_callback_transport"] = public[
                "invoke_callback_transport"
            ].replace("::api::D::*)", "::api::D::*const)")
        public["read_named_array_value"] = public["read_named_array_value"].replace(
            "::api::D::*)", "::api::D::*const)"
        )
    declarations = "\n".join(
        f'extern "C" int {fn}({param});' for fn, param in public.items()
    )
    header = root / "api.hpp"
    header.write_text(
        f"""#pragma once
namespace element {{
struct Record {{ int marker; }};
enum class Code : int {{ first = 11, second = 23, third = 41 }};
}}
namespace control {{
struct Record {{ int marker; }};
enum class Code : int {{ first = 11, second = 23, third = 41 }};
struct D {{
    int owner_values[2] = {{11, 31}};
    const element::Record first_scalar{{47}};
    const control::Record second_scalar{{53}};
    int read(int) const {{ return 31; }}
}}; }}
namespace api {{
using CallbackInput = {callback_input};
using Callback = int (*)(CallbackInput, bool, const element::Record&) noexcept({callback_nothrow});
using Selector = int (*)(int) noexcept;
using ReturnedCallback = int (*)(const element::Record&, CallbackInput) noexcept({callback_nothrow});
using ReferencedCallback = int(const element::Record&, int) noexcept({callback_nothrow});
using CallbackReference = ReferencedCallback{callback_reference};
struct D {{
    int value = 23;
    long wide = 37;
    int narrow2[2] = {{11, 23}};
    int narrow3[3] = {{11, 23, 37}};
    long wide2[2] = {{11, 23}};
    long wide3[3] = {{11, 23, 37}};
    int matrix23[2][3] = {{{{11, 23, 31}}, {{37, 41, 43}}}};
    int matrix32[3][2] = {{{{11, 23}}, {{31, 37}}, {{41, 43}}}};
    int flat[6] = {{11, 23, 31, 37, 41, 43}};
    int owner_values[2] = {{11, 23}};
    const element::Record first2[2] = {{{{11}}, {{23}}}};
    const element::Record first3[3] = {{{{11}}, {{23}}, {{41}}}};
    const control::Record second2[2] = {{{{11}}, {{31}}}};
    const control::Record second3[3] = {{{{11}}, {{31}}, {{43}}}};
    element::Code first_code2[2] = {{element::Code::first, element::Code::second}};
    element::Code first_code3[3] = {{element::Code::first, element::Code::second, element::Code::third}};
    control::Code second_code2[2] = {{control::Code::first, control::Code::second}};
    control::Code second_code3[3] = {{control::Code::first, control::Code::second, control::Code::third}};
    const element::Record first_scalar{{23}};
    const control::Record second_scalar{{31}};
    int read(int) const {{ return value; }}
    int qualified() const & noexcept {{ return value; }}
    int qualified() const && noexcept {{ return value; }}
    template<class Result, class Code>
    Result named(int seed, Code code, element::Record extra) const & noexcept {{
        return {{seed + static_cast<int>(code) + extra.marker}};
    }}
    static int argument_marker(const element::Record& value) {{ return value.marker; }}
    static int argument_marker(const element::Record* value) {{ return value ? value->marker : 0; }}
    template<class Argument>
    const element::Record& relay_argument(Argument argument) const & noexcept {{
        return argument_marker(argument) == 41 ? first_scalar : first2[0];
    }}
    const element::Record& result_record(element::Record*) const {{ return first_scalar; }}
    const control::Record& result_record(control::Record*) const {{ return second_scalar; }}
    template<class Result, class Record>
    Result relay_result(const element::Record& probe) const & noexcept {{
        const Record& value = result_record(static_cast<Record*>(nullptr));
        if constexpr (__is_same(Result, const Record*)) {{
            return probe.marker ? &value : nullptr;
        }} else {{
            return static_cast<Result>(value);
        }}
    }}
    int relay_callback(int first, Callback callback, int last) const & noexcept {{
        CallbackInput input = {callback_value};
        const element::Record probe{{41}};
        int initial = callback(input, false, probe);
        try {{
            return first + initial + callback(input, true, probe) + last;
        }} catch (int) {{
            return first + initial + last + 50;
        }}
    }}
    ReturnedCallback callback_factory(Selector select) const & noexcept;
    CallbackReference callback_reference_factory() const & noexcept;
    int relay_reference_callback(int first, CallbackReference callback, int last) const & noexcept {{
        const element::Record probe{{41}};
        const int initial = callback(probe, 13);
        try {{
            return first + initial + callback(probe, 0) + last;
        }} catch (int) {{
            return first + initial + last + 70;
        }}
    }}
    int relay_transport(int first, ReferencedCallback& callback, int last) const & noexcept {{
        return relay_reference_callback(first, static_cast<CallbackReference>(callback), last);
    }}
}};
using Owner = {owner};
using Field = {field} D::*;
using Method = int (Owner::*)(int) const;
using BaseField = int D::*;
using ExceptionMethod = int (D::*)() const {category}{spec};
using FieldArgument = Field const&;
using OwnerArgument = Method const&;
using CategoryArgument = BaseField{category};
using ExceptionArgument = ExceptionMethod&&;
using Array = {field} (D::*)[{extent}];
using Matrix = int (D::*){matrix};
using Rank = int (D::*){rank};
using OwnerArray = int (Owner::*)[2];
using Bound = int (D::*){bound_shape(release)};
using NamedRecord = const {elements}::Record (D::*)[{extent}];
using NamedCode = {elements}::Code (D::*)[{extent}];
using Scalar = const {elements}::Record D::*;
using Result = {elements}::Record;
using Input = {arguments}::Code;
using NamedMethod = {elements}::Record (D::*)(int, {arguments}::Code, element::Record) const & noexcept;
using InnerArgument = {inner_argument};
using InnerResult = const {elements}::Record {result_indirection};
using InnerMethod = const element::Record& (D::*)(InnerArgument) const & noexcept;
using ResultMethod = const {elements}::Record {result_indirection} (D::*)(const element::Record&) const & noexcept;
using CallbackMethod = int (D::*)(int, Callback, int) const & noexcept;
using CallbackFactory = ReturnedCallback (D::*)(Selector) const & noexcept;
using CallbackReferenceFactory = CallbackReference (D::*)() const & noexcept;
using ReferenceCallbackMethod = int (D::*)(int, CallbackReference, int) const & noexcept;
using TransportMethod = int (D::*)(int, ReferencedCallback&, int) const & noexcept;
using ArrayArgument = Array const&;
using MatrixArgument = Matrix&&;
using RankArgument = Rank const&;
using ArrayOwnerArgument = OwnerArray&;
using BoundArgument = Bound const&;
using NamedRecordArgument = NamedRecord const&;
using NamedArrayValueArgument = NamedRecord;
using NamedCodeArgument = NamedCode&&;
using ScalarArgument = Scalar const&;
using NamedScalarValue = const {elements}::Record Owner::*;
using NamedScalarValueArgument = NamedScalarValue;
using NamedScalarIndirectArgument = NamedScalarValue const*;
using NamedMethodArgument = NamedMethod const&;
using InnerMethodArgument = InnerMethod const&;
using ResultMethodArgument = ResultMethod&&;
using CallbackMethodArgument = CallbackMethod const&;
using CallbackFactoryArgument = CallbackFactory const&;
using CallbackReferenceArgument = CallbackReferenceFactory const&;
using ReferenceCallbackMethodArgument = ReferenceCallbackMethod const&;
using TransportArgument = TransportMethod{transport};
}}
{declarations}
extern "C" void set_probe_callback(const void*);
extern "C" void set_probe_reference(const void*);
extern "C" void get_probe_result(void*);
extern "C" void get_probe_reference(void*);
namespace late_element {{ using namespace element; }}
extern "C" int earlier_element(const late_element::Record (::api::D::*const &)[2]);
extern "C" int earlier_method(element::Record (api::D::*const &)
                             (int, element::Code, late_element::Record) const & noexcept);
namespace late_element {{ struct Record {{ int marker; }}; }}
""",
        encoding="utf-8",
    )
    bound_index = "[1][1]" if release.method else "[1]"
    argument_read = (
        "(receiver.*value)(&probe).marker + (receiver.*value)(nullptr).marker"
        if pointer_argument
        else "(receiver.*value)(static_cast<api::InnerArgument>(probe)).marker"
    )
    result_member_access = "." if release.method else "->"
    bodies = (
        "return static_cast<int>(api::D{}.*value);",
        "return (api::Owner{}.*value)(0);",
        "return api::D{}.*value;",
        "return (api::D{}.*value)();"
        if release.method
        else "api::D receiver; return (receiver.*value)();",
        f"return static_cast<int>((api::D{{}}.*value)[{extent - 1}]);",
        "return (api::D{}.*value)[1][0];",
        f"return (api::D{{}}.*value){rank_index};",
        "return (api::Owner{}.*value)[1];",
        f"return value ? (api::D{{}}.*value){bound_index} : 0;",
        f"return (api::D{{}}.*value)[{extent - 1}].marker;",
        f"return static_cast<int>((api::D{{}}.*value)[{extent - 1}]);",
        "return (api::D{}.*value).marker;",
        "api::D receiver; return (receiver.*value)(7, api::Input::second, {11}).marker;",
        f"api::D receiver; element::Record probe{{41}}; return {argument_read};",
        f"api::D receiver; return (receiver.*value)({{41}}){result_member_access}marker;",
        "api::D receiver; return (receiver.*value)(3, saved_callback, 7);",
        "api::D receiver; saved_result = (receiver.*value)(&select_callback); return saved_result != nullptr;",
        "api::D receiver; auto&& target = (receiver.*value)(); saved_reference = &target; return 1;",
        "api::D receiver; return (receiver.*value)(3, static_cast<api::CallbackReference>(*saved_reference_callback), 11);",
        "api::D receiver; return (receiver.*value)(3, *saved_reference_callback, 11);",
        f"return (api::D{{}}.*value)[{extent - 1}].marker;",
        "return (api::Owner{}.*value).marker;",
        "return (api::Owner{}.*(*value)).marker;",
    )
    provider = "\n".join(
        f'extern "C" int {fn}({param} value) {{ {body} }}'
        for (fn, param), body in zip(aliases.items(), bodies, strict=True)
    )
    provider = (
        f"""
static api::Callback saved_callback;
static api::ReturnedCallback saved_result;
static api::ReferencedCallback* saved_reference;
static api::ReferencedCallback* saved_reference_callback;
static int select_callback(int marker) noexcept {{ return marker + 1; }}
template<bool NoThrow>
static int returned_callback(const element::Record& probe, api::CallbackInput input) noexcept(NoThrow) {{
    if constexpr (!NoThrow) {{ if (input == 0) throw 11; }}
    return probe.marker + (input > 100 ? 29 : 17);
}}
api::ReturnedCallback api::D::callback_factory(Selector select) const & noexcept {{
    return select(41) == 42 ? &returned_callback<{callback_nothrow}> : nullptr;
}}
template<bool NoThrow>
static int referenced_callback(const element::Record& probe, int input) noexcept(NoThrow) {{
    if constexpr (!NoThrow) {{ if (input == 0) throw 17; }}
    return probe.marker + 2 * input;
}}
api::CallbackReference api::D::callback_reference_factory() const & noexcept {{
    return static_cast<CallbackReference>(referenced_callback<{callback_nothrow}>);
}}
extern "C" void set_probe_callback(const void* slot) {{
    saved_callback = *static_cast<const api::Callback*>(slot);
}}
extern "C" void set_probe_reference(const void* slot) {{
    saved_reference_callback = *static_cast<api::ReferencedCallback* const*>(slot);
}}
extern "C" void get_probe_result(void* slot) {{
    *static_cast<api::ReturnedCallback*>(slot) = saved_result;
}}
extern "C" void get_probe_reference(void* slot) {{
    *static_cast<api::ReferencedCallback**>(slot) = saved_reference;
}}
"""
        + provider
    )
    provider += """
extern "C" int earlier_element(const element::Record (api::D::*const &value)[2]) {
    return (api::D{}.*value)[1].marker;
}
extern "C" int earlier_method(element::Record (api::D::*const &value)
                              (int, element::Code, element::Record) const & noexcept) {
    api::D receiver;
    return (receiver.*value)(7, element::Code::second, {11}).marker;
}
"""
    flag = f"-std={standard}"
    common = [cc, flag, "-pedantic-errors", "-x", "c++", "-"]
    library = root / "libprobe.so"
    run(
        [*common, "-shared", "-fPIC", "-s", "-o", library],
        root,
        '#include "api.hpp"\n' + provider,
    )
    statements = [
        f"static_assert(__is_same(decltype(&{fn}), int (*)({type_})));"
        for fn, type_ in expected_types(release).items()
    ]
    # Keep the owner's layout fixed so signatures can be checked independently.
    field_member = "wide" if release.field else "value"
    array_member = f"{'wide' if release.field else 'narrow'}{extent}"
    matrix_member = "matrix32" if release.method else "matrix23"
    rank_member = "matrix23" if release.method else "flat"
    bound_member = "matrix23" if release.method else "narrow2"
    named_member = "second" if release.field else "first"
    run(
        [*common, "-L.", "-lprobe", "-o", "client"],
        root,
        '#include "api.hpp"\n#include <cstdio>\n'
        + "\n".join(statements)
        + f"""
static_assert(sizeof(element::Record) == sizeof(control::Record));
static_assert(alignof(element::Record) == alignof(control::Record));
static_assert(!__is_same(element::Record, control::Record));
static_assert(sizeof(element::Code) == sizeof(control::Code));
static_assert(alignof(element::Code) == alignof(control::Code));
static_assert(!__is_same(element::Code, control::Code));
template<bool NoThrow>
static int frozen_callback(api::CallbackInput input, bool request,
                           const element::Record& probe) noexcept(NoThrow) {{
    if constexpr (!NoThrow) {{ if (request) throw 7; }}
    return (input > 100 ? 29 : 17) + (probe.marker == 41 ? 0 : 100);
}}
template<bool NoThrow>
static int frozen_referenced_callback(const element::Record& probe, int input) noexcept(NoThrow) {{
    if constexpr (!NoThrow) {{ if (input == 0) throw 13; }}
    return probe.marker - input;
}}
int main() {{
    api::Field field = &api::D::{field_member};
    api::Method method = &api::Owner::read;
    api::BaseField category = &api::D::value;
    api::ExceptionMethod exception = &api::D::qualified;
    api::Array array = &api::D::{array_member};
    api::Matrix matrix = &api::D::{matrix_member};
    api::Rank rank = &api::D::{rank_member};
    api::OwnerArray owner_array = &api::Owner::owner_values;
#if __cplusplus >= 202002L
    api::Bound bound = &api::D::{bound_member};
#else
    api::Bound bound = nullptr;
#endif
    api::NamedRecord named_record = &api::D::{named_member}{extent};
    api::NamedCode named_code = &api::D::{named_member}_code{extent};
    api::Scalar scalar = &api::D::{named_member}_scalar;
    api::NamedMethod named_method = &api::D::named<api::Result, api::Input>;
    api::InnerMethod inner_method = &api::D::relay_argument<api::InnerArgument>;
    api::ResultMethod result_method = &api::D::relay_result<api::InnerResult, api::Result>;
    api::CallbackMethod callback_method = &api::D::relay_callback;
    api::Callback callback = &frozen_callback<{callback_nothrow}>;
    set_probe_callback(&callback);
    api::CallbackFactory factory = &api::D::callback_factory;
    if (!invoke_callback_factory(factory)) return 1;
    api::ReturnedCallback returned = nullptr;
    get_probe_result(&returned);
    if (!returned) return 2;
    const element::Record probe{{41}};
    const int initial = returned(probe, {callback_value});
    int callback_result;
    try {{ callback_result = initial + returned(probe, 0); }}
    catch (int) {{ callback_result = initial + 60; }}
    api::CallbackReferenceFactory reference_factory = &api::D::callback_reference_factory;
    if (!invoke_callback_reference(reference_factory)) return 3;
    api::ReferencedCallback* referenced = nullptr;
    get_probe_reference(&referenced);
    if (!referenced) return 4;
    const int reference_initial = (*referenced)(probe, 17);
    int reference_result;
    try {{ reference_result = reference_initial + (*referenced)(probe, 0); }}
    catch (int) {{ reference_result = reference_initial + 60; }}
    api::ReferenceCallbackMethod reference_callback_method = &api::D::relay_reference_callback;
    api::ReferencedCallback* reference_callback = &frozen_referenced_callback<{callback_nothrow}>;
    set_probe_reference(&reference_callback);
    api::TransportMethod transport_method = &api::D::relay_transport;
    api::NamedScalarValue scalar_value = &api::Owner::{named_member}_scalar;
    api::NamedScalarValue const indirect_scalar = scalar_value;
    std::printf("%d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d %d\\n", read_field(field), invoke_owner(method),
                read_category(static_cast<api::CategoryArgument>(category)),
                invoke_exception(static_cast<api::ExceptionArgument>(exception)),
                read_array(array), read_matrix(static_cast<api::MatrixArgument>(matrix)),
                read_rank(rank), read_array_owner(owner_array), read_bound(bound),
                read_named_record(named_record),
                read_named_enum(static_cast<api::NamedCodeArgument>(named_code)),
                read_named_scalar(scalar), invoke_named(named_method),
                invoke_inner_argument(inner_method),
                invoke_inner_result(static_cast<api::ResultMethodArgument>(result_method)),
                invoke_callback(callback_method), callback_result, reference_result,
                invoke_callback_reference_argument(reference_callback_method),
                invoke_callback_transport(transport_method), read_named_array_value(named_record),
                read_named_scalar_value(scalar_value), read_named_scalar_indirect(&indirect_scalar));
}}
""",
    )
    imports = run(["nm", "-u", "client"], root).stdout
    if not {
        *public,
        "set_probe_callback",
        "set_probe_reference",
        "get_probe_result",
        "get_probe_reference",
    } <= {line.split()[-1] for line in imports.splitlines()}:
        raise ValueError(
            f"{release}: the frozen client does not import every test export"
        )
    return inspect(
        library, header, backend, [flag], castxml_compiler=cc, clang_compiler=cc
    )


def expected_changes(old: Release, new: Release) -> set[str]:
    before, after = expected_types(old), expected_types(new)
    return {fn for fn in before if before[fn] != after[fn]}


def replay(
    root: Path, cc: str, standard: str, backend: str, *, reduced: bool = False
) -> dict:
    cc = resolve_driver(cc)
    releases = [
        Release(*parts) for parts in product((False, True), (False, True), Spelling)
    ]
    canonical = [
        release for release in releases if release.spelling is Spelling.PARAMETER_ALIAS
    ]
    with TABLE.open(encoding="utf-8") as table:
        schedule = [
            (
                Release(bool(field), bool(method)),
                Release(bool(next_field), bool(next_method)),
            )
            for field, method, next_field, next_method in (
                map(int, row) for row in csv.reader(table)
            )
        ]
    if len(schedule) != 16 or set(schedule) != set(product(canonical, repeat=2)):
        raise ValueError("invalid schedule for ordered field and method states")
    snapshots = {}
    paths = {}
    for release in canonical if reduced else releases:
        path = root / "-".join(str(int(value)) for value in release)
        paths[release] = path
        snapshots[release] = build(path, cc, standard, backend, release)
    rows = {}
    named_record_values = ((23, 41), (31, 43))
    named_scalar_values = ((23, 47), (31, 53))
    callback_values = ((77, 44), (89, 68))
    returned_values = ((118, 116), (130, 128))
    for old, new in schedule if reduced else product(releases, repeat=2):
        judgement = CHECKER.judge(snapshots[old], snapshots[new])
        findings = sorted(
            (change.symbol, change.old_value, change.new_value)
            for change in judgement.findings
            if change.kind == "FUNC_PARAMS_CHANGED"
        )
        changed = expected_changes(old, new)
        verdict = "BREAKING" if changed else "NO_CHANGE"
        old_types, new_types = expected_types(old), expected_types(new)
        expected_findings = sorted((fn, old_types[fn], new_types[fn]) for fn in changed)
        if (
            findings != expected_findings
            or any(
                change.kind == "PARAM_POINTER_LEVEL_CHANGED"
                for change in judgement.findings
            )
            or judgement.verdict != verdict
        ):
            raise ValueError(
                f"{backend} {old} -> {new}: {judgement.verdict}, {findings}"
            )
        client = None
        if not changed:
            client = observe_client(paths[old], paths[new])
            bound_value = 0 if standard == "c++17" else 41 if old.method else 23
            expected = (
                37 if old.field else 23,
                31 if old.method else 23,
                23,
                23,
                37 if old.method else 23,
                31 if old.method else 37,
                41,
                31 if old.method else 23,
                bound_value,
                named_record_values[old.field][old.method],
                41 if old.method else 23,
                31 if old.field else 23,
                41,
                34 if inner_argument_type(old).endswith("*") else 23,
                31 if old.field else 23,
                callback_values[old.field][old.method],
                returned_values[old.field][old.method],
                116 if old.method else 135,
                83 if old.method else 112,
                83 if old.method else 112,
                named_record_values[old.field][old.method],
                named_scalar_values[old.field][old.method],
                named_scalar_values[old.field][old.method],
            )
            if client != expected:
                raise ValueError(
                    f"{old} -> {new}: unexpected frozen client values {client}"
                )
        rows[old, new] = (findings, judgement.verdict, client)
    for (old, new), values in rows.items():
        if (
            values
            != rows[
                old._replace(spelling=Spelling.PARAMETER_ALIAS),
                new._replace(spelling=Spelling.PARAMETER_ALIAS),
            ]
        ):
            raise ValueError("reference alias spelling changed the observed comparison")
    return {
        "compiler": run([cc, "--version"], root).stdout.splitlines()[0],
        "backend": backend,
        "standard": standard,
        "compiled_releases": len(snapshots),
        "executed_scenarios": len(rows),
        "compact_rows": [rows[pair] for pair in schedule],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang++")
    parser.add_argument("--backend", choices=("clang", "castxml"), default="clang")
    parser.add_argument("--std", choices=STANDARDS, default="c++17")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="abiforge-member-reference-aliases-"
    ) as tmp:
        receipt = replay(
            Path(tmp), args.cc, args.std, args.backend, reduced=args.reduced
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
