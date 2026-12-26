"""Compare header-only SYCL interfaces and compile existing client source.

Each pair shares one binary. The public templates call SYCL via dependent
lookup, so the checker can read their declarations without parsing the
implementation's entire header tree. The compiler oracle instantiates the
templates against real SYCL headers in the host and device passes.
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

from abiforge.run.sycl_bundle_states import bundle_alias
from abiforge.run.sycl_toolchains import SyclToolchain, record

_PARAMS = "header_only_function_params_changed"
_REMOVED = "inline_function_removed"
_BODY = "template_body_changed"

_REDUCTION = """template <class Buffer, class Handler, class Op>
inline auto make_reduction(Buffer &buffer, Handler &h, Op op) {
    return reduction(buffer, h, op);
}
"""
_GROUP = """template <class Group, class T, class Op>
inline T fold_group(Group group, T value, Op op) {
    return reduce_over_group(group, value, op);
}
"""
_COPY = """template <class Queue, class Event>
inline auto copy_after(Queue &q, int *dst, const int *src, const Event &done) {
    return q.memcpy(dst, src, sizeof(int), done);
}
"""

_MARRAY = """#include <cstddef>
namespace sycl { inline namespace _V1 {
template <class T, std::size_t N> class marray;
}}
template <class T>
inline sycl::marray<T, WIDTH> broadcast_array(T value) {
    return sycl::marray<T, WIDTH>(value);
}
"""

_VEC = """namespace sycl { inline namespace _V1 {
template <class T, int N> class vec;
}}
template <class T>
inline T first_lane(sycl::vec<T, WIDTH> value) {
    return value[0];
}
"""

_QUANTIZE = """template <class Scalar>
inline RESULT quantize_sample(float value) {
    return static_cast<RESULT>(value);
}
"""

_DEVICE_COPYABLE = """#include <type_traits>
struct DevicePayload {
    int value;
    ~DevicePayload() {}
    operator int() const { return value; }
};
namespace sycl { inline namespace _V1 {
template <typename T> struct is_device_copyable;
template <> struct is_device_copyable<::DevicePayload> : std::TRAIT_type {};
}}
using CaptureTrait = sycl::is_device_copyable<DevicePayload>;
"""

_STREAM = """template <class Stream, class Handler>
inline Stream make_kernel_stream(Handler &h, unsigned total, unsigned per_item) {
    return Stream(total, per_item, h);
}
"""

_BUFFER_ACCESSOR = """namespace sycl { inline namespace _V1 {
namespace access {
enum class mode : int;
enum class target : int;
enum class placeholder : int;
}
template <class T, int D, access::mode M, access::target G, access::placeholder P,
          class Properties> class accessor;
}}
template <class T, sycl::access::target Target, sycl::access::placeholder Placeholder,
          class Properties>
inline T first_buffer_element(sycl::accessor<T, 1, static_cast<sycl::access::mode>(ACCESS_MODE),
                                             Target, Placeholder, Properties> values) {
    return values[0];
}
"""

_LOCAL_ACCESSOR = """namespace sycl { inline namespace _V1 {
template <class T, int D> class local_accessor;
}}
template <class T>
inline unsigned local_extent(sycl::local_accessor<T, RANK> values) {
    return static_cast<unsigned>(values.size());
}
"""

_DEVICE_INFO = """namespace sycl { inline namespace _V1 {
template <int D> class range;
namespace info::device { template <int D> struct max_work_item_sizes; }
}}
template <int Rank = DEFAULT_RANK, class Device>
inline sycl::range<Rank> device_local_limits(const Device &device) {
    return device.template get_info<sycl::info::device::max_work_item_sizes<Rank>>();
}
"""

_TILE_RANGE = """namespace sycl { inline namespace _V1 {
template <int D> class nd_range;
}}
template <int Rank = DEFAULT_RANK, class Extent>
inline sycl::nd_range<Rank> make_tiles(Extent global, Extent local) {
    return sycl::nd_range<Rank>(global, local);
}
"""


_SAMPLED_IMAGE = """namespace sycl { inline namespace _V1 {
template <int Dimensions, class Allocator> class sampled_image;
}}
template <class Allocator>
inline unsigned sampled_pixel_count(const sycl::sampled_image<RANK, Allocator> &image) {
    return static_cast<unsigned>(image.size());
}
"""

_HOST_IMAGE = """namespace sycl { inline namespace _V1 {
namespace access { enum class mode : int; }
template <class T, int Dimensions, access::mode Mode> class host_unsampled_image_accessor;
}}
template <class T>
inline T read_host_pixel(const sycl::host_unsampled_image_accessor<
        T, 1, static_cast<sycl::access::mode>(ACCESS_MODE)> &image) {
    return image.read(0);
}
"""


# Use the DPC++ enum values with forward declarations so this fixture's
# public AST stays small. The client instantiates it with the SDK's types.
_MULTI_PTR_DECL = """namespace sycl { inline namespace _V1 {
namespace access {
enum class address_space : int;
enum class decorated : int;
}
template <class T, access::address_space Space, access::decorated Decorated>
class multi_ptr;
}}
"""

_MULTI_PTR_PARAM = (
    _MULTI_PTR_DECL
    + """
template <class T>
inline T load_sample(sycl::multi_ptr<T,
        static_cast<sycl::access::address_space>(SPACE),
        static_cast<sycl::access::decorated>(0)> ptr) {
    return *ptr;
}
"""
)


_MULTI_PTR_RETURN = (
    _MULTI_PTR_DECL
    + """namespace sycl { inline namespace _V1 {
template <access::address_space Space, access::decorated Decorated, class T>
multi_ptr<T, Space, Decorated> address_space_cast(T*);
}}

template <class T>
inline sycl::multi_ptr<T, static_cast<sycl::access::address_space>(SPACE),
                          static_cast<sycl::access::decorated>(0)> make_pointer(T* p) {
    return sycl::address_space_cast<static_cast<sycl::access::address_space>(SPACE),
                                    static_cast<sycl::access::decorated>(0)>(p);
}
"""
)

_MULTI_PTR_CONST_RETURN = _MULTI_PTR_RETURN.replace(
    "inline sycl::multi_ptr<T,", "inline sycl::multi_ptr<const T,"
).replace(">(p);", ">(static_cast<const T*>(p));")
_MULTI_PTR_READ_CLIENT = """
void read_sample(sycl::queue &q, int *in, int *out) {
    q.single_task([=] { *out = *make_pointer(in); });
}
"""

_MULTI_PTR_NARROW = (
    _MULTI_PTR_DECL
    + """
template <class T>
inline sycl::multi_ptr<T, static_cast<sycl::access::address_space>(SPACE),
                          static_cast<sycl::access::decorated>(0)>
narrow_pointer(sycl::multi_ptr<T, static_cast<sycl::access::address_space>(4),
                                 static_cast<sycl::access::decorated>(1)> pointer) {
    using result = sycl::multi_ptr<T, static_cast<sycl::access::address_space>(SPACE),
                                      static_cast<sycl::access::decorated>(0)>;
    return static_cast<result>(pointer);
}
"""
)


# The DPC++ enumerators below encode relaxed order, device scope, and global
# address space. The client passes the SDK's atomic_ref specialization.
_ATOMIC_REF = """namespace sycl { inline namespace _V1 {
enum class memory_order : int;
enum class memory_scope : int;
namespace access { enum class address_space : int; }
template <class T, memory_order Order, memory_scope Scope, access::address_space Space>
class atomic_ref;
}}

template <class T>
inline T load_atomic(sycl::atomic_ref<T, static_cast<sycl::memory_order>(0),
                                     static_cast<sycl::memory_scope>(3),
                                     static_cast<sycl::access::address_space>(1)> &value) {
    return value.load();
}
"""

_ATOMIC_REF_CLIENT = """
void load(sycl::queue &q, int *in, int *out) {
    q.single_task([=] {
        sycl::atomic_ref<int, sycl::memory_order::relaxed, sycl::memory_scope::device,
                         sycl::access::address_space::global_space> value(*in);
        *out = load_atomic(value);
    });
}
"""


@dataclass(frozen=True)
class SyclHeaderEdit:
    name: str
    subject: str
    old: str
    new: str
    client: str
    expected: tuple[str, ...]
    client_edit: tuple[str, str] | None = None
    device_only: bool = False
    expected_verdict: str | None = None
    persist: bool = False
    finding_symbol: str | None = None
    #: The body names the edited type as well. An older Clang does not record the
    #: template arguments of a dependent call, so the finding on it may be missing.
    body_too: bool = False


def _atomic_capability_edit(owner: str) -> SyclHeaderEdit:
    header = """namespace sycl { inline namespace _V1 { namespace info::OWNER {
struct atomic_memory_order_capabilities;
struct atomic_memory_scope_capabilities;
}}}
template <class Owner, class Descriptor = sycl::info::OWNER::atomic_memory_KIND_capabilities>
inline typename Descriptor::return_type atomic_capabilities(const Owner &owner) {
    return owner.template get_info<Descriptor>();
}
""".replace("OWNER", owner)
    client = """
#include <type_traits>
#include <vector>
bool supports_atomic_order(const sycl::OWNER &owner) {
    auto capabilities = atomic_capabilities(owner);
    static_assert(std::is_same_v<decltype(capabilities), std::vector<sycl::memory_order>>,
                  "atomic_capabilities must return memory orders");
    return !capabilities.empty();
}
""".replace("OWNER", owner)
    return SyclHeaderEdit(
        f"{owner}_atomic_capabilities_descriptor_changed",
        "atomic_capabilities",
        header.replace("KIND", "order"),
        header.replace("KIND", "scope"),
        client,
        ("template_param_default_changed",),
        ("std::vector<sycl::memory_order>", "std::vector<sycl::memory_scope>"),
    )


def _queue_declarations(*, adaptive: bool) -> str:
    if adaptive:
        return """namespace hipsycl::sycl { class queue; class device; }
namespace sycl { using namespace ::hipsycl::sycl; }
namespace cl::sycl { using namespace ::hipsycl::sycl; }
"""
    return """namespace sycl { inline namespace _V1 { class queue; class device; }}
namespace cl { namespace sycl = ::sycl; }
"""


def queue_alias_edit(*, adaptive: bool, retarget: bool) -> SyclHeaderEdit:
    header = _queue_declarations(adaptive=adaptive)
    target = "device" if retarget else "queue"
    return SyclHeaderEdit(
        "legacy_queue_alias_retargeted" if retarget else "legacy_queue_alias_respelled",
        "PublicQueue",
        header + "using PublicQueue = cl::sycl::queue;\n",
        header + f"using PublicQueue = sycl::{target};\n",
        """#include <CL/sycl.hpp>
#include <type_traits>
static_assert(std::is_same_v<PublicQueue, cl::sycl::queue>, "PublicQueue changed");
""",
        ("typedef_base_changed",) if retarget else (),
        ("cl::sycl::queue", "sycl::device") if retarget else None,
        expected_verdict="BREAKING" if retarget else None,
        persist=True,
    )


def _legacy_queue_alias_edit(*, adaptive: bool = False) -> SyclHeaderEdit:
    header = (
        _queue_declarations(adaptive=adaptive) + "using PublicQueue = sycl::queue;\n"
    )
    return SyclHeaderEdit(
        "legacy_queue_alias_withdrawn",
        "LegacyQueue",
        header + "using LegacyQueue = cl::sycl::queue;\n",
        header,
        """#include <CL/sycl.hpp>
#include <type_traits>
using ClientQueue = LegacyQueue;
static_assert(std::is_same_v<ClientQueue, cl::sycl::queue>);
void wait_for_queue(ClientQueue &queue) { queue.wait(); }
""",
        ("typedef_removed",),
        ("LegacyQueue", "PublicQueue"),
    )


def _vector_builtin_edit(
    builtin: str, vector: str, operands: tuple[str, ...], *, scalar_result: bool = False
) -> SyclHeaderEdit:
    subject = f"apply_{builtin}"
    parameters = ", ".join(f"Vector {part}" for part in operands)
    retained_parameters = ", ".join(f"Vector {part}" for part in operands[:-1])
    arguments = ", ".join(operands)
    default_arguments = ", ".join((*operands[:-1], "Vector(4)"))
    values = [f"sycl::{vector}({index})" for index, _ in enumerate(operands, 1)]
    old_call = f"{subject}({', '.join(values)})"
    new_call = f"{subject}({', '.join(values[:-1])})"
    result = "result" if scalar_result else "result[0]"
    return SyclHeaderEdit(
        f"{builtin}_vector_operand_withdrawn",
        subject,
        f"""template <class Vector>
inline auto {subject}({parameters}) {{
    return {builtin}({arguments});
}}
""",
        f"""template <class Vector>
inline auto {subject}({retained_parameters}) {{
    return {builtin}({default_arguments});
}}
""",
        f"""
void run_builtin(sycl::queue &q, float *out) {{
    q.single_task([=] {{
        auto result = {old_call};
        *out = static_cast<float>({result});
    }});
}}
""",
        (_PARAMS,),
        (old_call, new_call),
    )


_PORTABLE_VECTOR_BUILTIN_EDITS = (
    _vector_builtin_edit("fma", "float4", ("x", "y", "z")),
    _vector_builtin_edit("clamp", "float4", ("x", "lo", "hi")),
    _vector_builtin_edit("dot", "float4", ("x", "y"), scalar_result=True),
)
_VECTOR_BUILTIN_EDITS = (
    *_PORTABLE_VECTOR_BUILTIN_EDITS,
    # The pinned AdaptiveCpp SDK has no matching overloads for these vectors.
    _vector_builtin_edit("add_sat", "int4", ("x", "y")),
    _vector_builtin_edit("isgreater", "float4", ("x", "y")),
)


_RUNTIME_INTERFACE_EDITS = (
    SyclHeaderEdit(
        "buffer_factory_requires_command_group",
        "open_buffer_window",
        """template <class Accessor, class Buffer>
inline Accessor open_buffer_window(Buffer &buffer) {
    return Accessor(buffer);
}
""",
        """template <class Accessor, class Buffer, class Handler>
inline Accessor open_buffer_window(Buffer &buffer, Handler &handler) {
    return Accessor(buffer, handler);
}
""",
        """
void load(sycl::queue &q, sycl::buffer<int, 1> &buffer, int *out) {
    q.submit([&](sycl::handler &h) {
        using Window = sycl::accessor<int, 1, sycl::access_mode::read,
                                      sycl::target::device, sycl::access::placeholder::true_t>;
        auto window = open_buffer_window<Window>(buffer);
        h.require(window);
        h.single_task([=] { *out = window[0]; });
    });
}
""",
        (_PARAMS,),
        (
            """sycl::access::placeholder::true_t>;
        auto window = open_buffer_window<Window>(buffer);
        h.require(window);""",
            """sycl::access::placeholder::false_t>;
        auto window = open_buffer_window<Window>(buffer, h);""",
        ),
    ),
    SyclHeaderEdit(
        "platform_device_type_filter_withdrawn",
        "devices_on",
        """template <class Platform, class Type>
inline auto devices_on(const Platform &platform, Type type) {
    return platform.get_devices(type);
}
""",
        """template <class Platform>
inline auto devices_on(const Platform &platform) {
    return platform.get_devices();
}
""",
        """
std::vector<sycl::device> query_cpu_devices(const sycl::platform &platform) {
    return devices_on(platform, sycl::info::device_type::cpu);
}
""",
        (_PARAMS,),
        ("devices_on(platform, sycl::info::device_type::cpu)", "devices_on(platform)"),
    ),
    SyclHeaderEdit(
        "callback_device_selector_withdrawn",
        "select_device",
        """template <class Device, class Selector>
inline Device select_device(Selector selector) {
    return Device(selector);
}
""",
        """template <class Device>
inline Device select_device() {
    return Device();
}
""",
        """
sycl::device choose_cpu() {
    auto cpu_score = [](const sycl::device &candidate) {
        return candidate.is_cpu() ? 1 : -1;
    };
    return select_device<sycl::device>(cpu_score);
}
""",
        (_PARAMS,),
        ("select_device<sycl::device>(cpu_score)", "select_device<sycl::device>()"),
    ),
    SyclHeaderEdit(
        "context_async_handler_withdrawn",
        "make_context",
        """template <class Context, class Devices, class AsyncHandler>
inline Context make_context(const Devices &devices, AsyncHandler notify) {
    return Context(devices, notify);
}
""",
        """template <class Context, class Devices>
inline Context make_context(const Devices &devices) {
    return Context(devices);
}
""",
        """
sycl::context context_for(const std::vector<sycl::device> &devices) {
    auto notify = [](sycl::exception_list) {};
    return make_context<sycl::context>(devices, notify);
}
""",
        (_PARAMS,),
        (
            "make_context<sycl::context>(devices, notify)",
            "make_context<sycl::context>(devices)",
        ),
    ),
)

HEADER_EDITS = (
    _legacy_queue_alias_edit(),
    *(queue_alias_edit(adaptive=False, retarget=change) for change in (False, True)),
    *_VECTOR_BUILTIN_EDITS,
    *_RUNTIME_INTERFACE_EDITS,
    SyclHeaderEdit(
        "kernel_bundle_alias_executable_to_input",
        "PublicKernelBundle",
        bundle_alias("executable"),
        bundle_alias("input"),
        """
#include <type_traits>
using Expected = sycl::kernel_bundle<sycl::bundle_state::executable>;
static_assert(std::is_same_v<PublicKernelBundle, Expected>,
              "PublicKernelBundle must name an executable bundle");
""",
        ("typedef_base_changed",),
        ("bundle_state::executable>", "bundle_state::input>"),
        expected_verdict="BREAKING",
        persist=True,
    ),
    SyclHeaderEdit(
        "reduction_identity_required",
        "make_reduction",
        _REDUCTION,
        """template <class Buffer, class Handler, class Op, class T>
inline auto make_reduction(Buffer &buffer, Handler &h, Op op, T identity) {
    return reduction(buffer, h, identity, op);
}
""",
        """
void sum(sycl::queue &q, sycl::buffer<int> &buffer) {
    q.submit([&](sycl::handler &h) {
        auto sum = make_reduction(buffer, h, sycl::plus<int>{});
        h.parallel_for(sycl::range<1>(16), sum,
            [=](sycl::id<1>, auto &out) { out += 1; });
    });
}
""",
        (_PARAMS,),
        (
            "make_reduction(buffer, h, sycl::plus<int>{})",
            "make_reduction(buffer, h, sycl::plus<int>{}, 0)",
        ),
    ),
    SyclHeaderEdit(
        "group_algorithm_withdrawn",
        "fold_group",
        _GROUP,
        "",
        """
void fold(sycl::queue &q, int *result) {
    q.parallel_for(sycl::nd_range<1>(16, 16), [=](sycl::nd_item<1> it) {
        int total = fold_group(it.get_group(), 1, sycl::plus<int>{});
        if (it.get_local_id(0) == 0) result[0] = total;
    });
}
""",
        (_REMOVED,),
    ),
    SyclHeaderEdit(
        "device_only_group_algorithm_withdrawn",
        "fold_group",
        "#ifdef __SYCL_DEVICE_ONLY__\n" + _GROUP + "#endif\n",
        "",
        """
void fold(sycl::queue &q, int *result) {
    q.parallel_for(sycl::nd_range<1>(16, 16), [=](sycl::nd_item<1> it) {
#ifdef __SYCL_DEVICE_ONLY__
        int total = fold_group(it.get_group(), 1, sycl::plus<int>{});
#else
        int total = 0;
#endif
        if (it.get_local_id(0) == 0) result[0] = total;
    });
}
""",
        (_REMOVED,),
        device_only=True,
    ),
    SyclHeaderEdit(
        "sub_group_peer_lane_parameter_withdrawn",
        "read_sub_group_lane",
        """template <class Group, class T, class Id>
inline T read_sub_group_lane(Group group, T value, Id lane) {
    return select_from_group(group, value, lane);
}
""",
        """template <class Group, class T>
inline T read_sub_group_lane(Group group, T value) {
    return select_from_group(group, value, typename Group::id_type(0));
}
""",
        """
void select_peer(sycl::queue &q, int *out) {
    q.parallel_for(sycl::nd_range<1>(16, 16), [=](sycl::nd_item<1> item) {
        auto group = item.get_sub_group();
        int value = static_cast<int>(item.get_local_linear_id());
        out[item.get_global_linear_id()] = read_sub_group_lane(group, value, sycl::id<1>(1));
    });
}
""",
        (_PARAMS,),
        (
            "read_sub_group_lane(group, value, sycl::id<1>(1))",
            "read_sub_group_lane(group, value)",
        ),
    ),
    SyclHeaderEdit(
        "group_barrier_scope_parameter_withdrawn",
        "synchronize_group",
        """template <class Group, class Scope>
inline void synchronize_group(Group group, Scope scope) {
    group_barrier(group, scope);
}
""",
        """template <class Group>
inline void synchronize_group(Group group) {
    group_barrier(group);
}
""",
        """
void synchronize(sycl::queue &q, int *out) {
    q.parallel_for(sycl::nd_range<1>(8, 8), [=](sycl::nd_item<1> item) {
        auto group = item.get_group();
        out[item.get_global_linear_id()] = static_cast<int>(item.get_local_linear_id());
        synchronize_group(group, sycl::memory_scope::work_group);
    });
}
""",
        (_PARAMS,),
        (
            "synchronize_group(group, sycl::memory_scope::work_group)",
            "synchronize_group(group)",
        ),
    ),
    SyclHeaderEdit(
        "atomic_fence_scope_parameter_withdrawn",
        "fence_memory",
        """template <class Scope, class Order>
inline void fence_memory(Order order, Scope scope) {
    atomic_fence(order, scope);
}
""",
        """template <class Scope, class Order>
inline void fence_memory(Order order) {
    atomic_fence(order, Scope::work_group);
}
""",
        """
void synchronize(sycl::queue &q, int *out) {
    q.parallel_for(sycl::nd_range<1>(8, 8), [=](sycl::nd_item<1> item) {
        out[item.get_global_linear_id()] = static_cast<int>(item.get_local_linear_id());
        fence_memory<sycl::memory_scope>(sycl::memory_order::acq_rel, sycl::memory_scope::device);
    });
}
""",
        (_PARAMS,),
        (
            "sycl::memory_order::acq_rel, sycl::memory_scope::device",
            "sycl::memory_order::acq_rel",
        ),
    ),
    SyclHeaderEdit(
        "multi_ptr_address_space_changed",
        "load_sample",
        _MULTI_PTR_PARAM.replace("SPACE", "1"),  # global_space
        _MULTI_PTR_PARAM.replace("SPACE", "3"),  # local_space
        """
void load(sycl::queue &q, int *in, int *out) {
    q.submit([&](sycl::handler &h) {
        sycl::local_accessor<int, 1> local(sycl::range<1>(1), h);
        h.parallel_for(sycl::nd_range<1>(1, 1), [=](sycl::nd_item<1>) {
            auto global_ptr = sycl::address_space_cast<
                sycl::access::address_space::global_space,
                sycl::access::decorated::no>(in);
            auto local_ptr = local.get_multi_ptr<sycl::access::decorated::no>();
            *local_ptr = *global_ptr;
            *out = load_sample(global_ptr);
        });
    });
}
""",
        (_PARAMS,),
        ("load_sample(global_ptr)", "load_sample(local_ptr)"),
    ),
    SyclHeaderEdit(
        "multi_ptr_return_space_changed",
        "make_pointer",
        _MULTI_PTR_RETURN.replace("SPACE", "1"),  # global_space
        _MULTI_PTR_RETURN.replace("SPACE", "4"),  # generic_space
        """
#include <type_traits>
void load(sycl::queue &q, int *in, int *out) {
    q.single_task([=] {
        using expected = sycl::multi_ptr<int, sycl::access::address_space::global_space,
                                              sycl::access::decorated::no>;
        static_assert(std::is_same_v<decltype(make_pointer(in)), expected>,
                      "make_pointer return type must preserve the expected address space");
        *out = *make_pointer(in);
    });
}
""",
        ("func_return_changed",),
        ("global_space", "generic_space"),
        body_too=True,
    ),
    SyclHeaderEdit(
        "multi_ptr_decoration_changed",
        "load_sample",
        _MULTI_PTR_PARAM.replace("SPACE", "1"),
        _MULTI_PTR_PARAM.replace("SPACE", "1").replace(
            "sycl::access::decorated>(0)", "sycl::access::decorated>(1)"
        ),
        """
void copy(sycl::queue &q, int *in, int *out) {
    q.single_task([=] {
        auto ptr = sycl::address_space_cast<sycl::access::address_space::global_space,
                                            sycl::access::decorated::no>(in);
        *out = load_sample(ptr);
    });
}
""",
        (_PARAMS,),
        ("sycl::access::decorated::no", "sycl::access::decorated::yes"),
    ),
    SyclHeaderEdit(
        "multi_ptr_return_element_const_added",
        "make_pointer",
        _MULTI_PTR_RETURN.replace("SPACE", "1"),
        _MULTI_PTR_CONST_RETURN.replace("SPACE", "1"),
        _MULTI_PTR_READ_CLIENT.replace(
            "*out = *make_pointer(in);", "*make_pointer(in) = 23;"
        ),
        ("func_return_changed",),
        ("*make_pointer(in) = 23;", "*out = *make_pointer(in);"),
        persist=True,
        body_too=True,
    ),
    SyclHeaderEdit(
        "multi_ptr_return_element_const_respelling",
        "make_pointer",
        _MULTI_PTR_CONST_RETURN.replace("SPACE", "1"),
        _MULTI_PTR_CONST_RETURN.replace("SPACE", "1").replace("const T", "T const"),
        _MULTI_PTR_READ_CLIENT,
        (),
        persist=True,
    ),
    SyclHeaderEdit(
        "multi_ptr_generic_narrowing_target_changed",
        "narrow_pointer",
        _MULTI_PTR_NARROW.replace("SPACE", "1"),  # global_space
        _MULTI_PTR_NARROW.replace("SPACE", "3"),  # local_space
        """
#include <type_traits>
void load(sycl::queue &q, int *in, int *out) {
    q.submit([&](sycl::handler &h) {
        sycl::local_accessor<int, 1> local(sycl::range<1>(1), h);
        h.parallel_for(sycl::nd_range<1>(1, 1), [=](sycl::nd_item<1>) {
            auto global_ptr = sycl::address_space_cast<
                sycl::access::address_space::global_space,
                sycl::access::decorated::no>(in);
            auto local_ptr = local.get_multi_ptr<sycl::access::decorated::no>();
            *local_ptr = *global_ptr;
            auto source = global_ptr;
            sycl::multi_ptr<int, sycl::access::address_space::generic_space,
                                 sycl::access::decorated::yes> generic;
            generic = source;
            auto narrowed = narrow_pointer(generic);
            static_assert(std::is_same_v<decltype(narrowed), decltype(source)>,
                          "narrow_pointer must return the original address space");
            *out = *narrowed;
        });
    });
}
""",
        ("func_return_changed",),
        ("source = global_ptr", "source = local_ptr"),
        body_too=True,
    ),
    SyclHeaderEdit(
        "atomic_ref_default_order_changed",
        "load_atomic",
        _ATOMIC_REF,
        _ATOMIC_REF.replace(
            "sycl::memory_order>(0)", "sycl::memory_order>(4)"
        ),  # acq_rel
        _ATOMIC_REF_CLIENT,
        (_PARAMS,),
        ("sycl::memory_order::relaxed", "sycl::memory_order::acq_rel"),
    ),
    SyclHeaderEdit(
        "atomic_ref_default_scope_changed",
        "load_atomic",
        _ATOMIC_REF,
        _ATOMIC_REF.replace(
            "sycl::memory_scope>(3)", "sycl::memory_scope>(2)"
        ),  # work_group
        _ATOMIC_REF_CLIENT,
        (_PARAMS,),
        ("sycl::memory_scope::device", "sycl::memory_scope::work_group"),
    ),
    SyclHeaderEdit(
        "atomic_ref_address_space_changed",
        "load_atomic",
        _ATOMIC_REF,
        _ATOMIC_REF.replace(
            "sycl::access::address_space>(1)", "sycl::access::address_space>(4)"
        ),  # generic_space
        _ATOMIC_REF_CLIENT,
        (_PARAMS,),
        (
            "sycl::access::address_space::global_space",
            "sycl::access::address_space::generic_space",
        ),
    ),
    SyclHeaderEdit(
        "atomic_ref_compare_exchange_failure_order_withdrawn",
        "replace_atomic",
        """template <class Atomic, class T, class Order, class Scope>
inline bool replace_atomic(Atomic &value, T &expected, T desired, Order success,
                           Order failure, Scope scope) {
    return value.compare_exchange_strong(expected, desired, success, failure, scope);
}
""",
        """template <class Atomic, class T, class Order, class Scope>
inline bool replace_atomic(Atomic &value, T &expected, T desired, Order success,
                           Scope scope) {
    return value.compare_exchange_strong(expected, desired, success, scope);
}
""",
        """
void replace(sycl::queue &q, int *in, bool *out) {
    q.single_task([=] {
        sycl::atomic_ref<int, sycl::memory_order::relaxed, sycl::memory_scope::device,
                         sycl::access::address_space::global_space> value(*in);
        int expected = 1;
        *out = replace_atomic(value, expected, 2, sycl::memory_order::acquire,
                              sycl::memory_order::relaxed, sycl::memory_scope::device);
    });
}
""",
        (_PARAMS,),
        (
            "sycl::memory_order::relaxed, sycl::memory_scope::device);",
            "sycl::memory_scope::device);",
        ),
    ),
    SyclHeaderEdit(
        "event_dependent_usm_copy_withdrawn",
        "copy_after",
        _COPY,
        """template <class Queue>
inline auto copy_after(Queue &q, int *dst, const int *src) {
    return q.memcpy(dst, src, sizeof(int));
}
""",
        """
void copy(sycl::queue &q, int *dst, const int *src, const sycl::event &done) {
    copy_after(q, dst, src, done);
}
""",
        (_PARAMS,),
        ("copy_after(q, dst, src, done)", "copy_after(q, dst, src)"),
    ),
    SyclHeaderEdit(
        "event_dependent_usm_copy_unchanged",
        "copy_after",
        _COPY,
        _COPY,
        """
void copy(sycl::queue &q, int *dst, const int *src, const sycl::event &done) {
    copy_after(q, dst, src, done);
}
""",
        (),
    ),
    SyclHeaderEdit(
        "marray_return_extent_changed",
        "broadcast_array",
        _MARRAY.replace("WIDTH", "4"),
        _MARRAY.replace("WIDTH", "8"),
        """
#include <type_traits>
void use_array(sycl::queue &q, int *out) {
    q.single_task([=] {
        auto value = broadcast_array(7);
        static_assert(std::is_same_v<decltype(value), sycl::marray<int, 4>>,
                      "broadcast_array return extent changed");
        *out = value[0];
    });
}
""",
        ("func_return_changed",),
        ("sycl::marray<int, 4>", "sycl::marray<int, 8>"),
        body_too=True,
    ),
    SyclHeaderEdit(
        "vec_parameter_width_changed",
        "first_lane",
        _VEC.replace("WIDTH", "4"),
        _VEC.replace("WIDTH", "8"),
        """
void use_vec(sycl::queue &q, int *out) {
    q.single_task([=] {
        *out = first_lane(sycl::vec<int, 4>(7));
    });
}
""",
        (_PARAMS,),
        ("sycl::vec<int, 4>", "sycl::vec<int, 8>"),
    ),
    SyclHeaderEdit(
        "half_result_promoted_to_float",
        "quantize_sample",
        _QUANTIZE.replace("RESULT", "Scalar"),
        _QUANTIZE.replace("RESULT", "float"),
        """
#include <type_traits>
void test_half(sycl::queue &q, float *out) {
    q.single_task([=] {
        auto value = quantize_sample<sycl::half>(1.5f);
        static_assert(std::is_same_v<decltype(value), sycl::half>,
                      "quantize_sample result type changed");
        *out = static_cast<float>(value);
    });
}
""",
        ("func_return_changed",),
        ("decltype(value), sycl::half", "decltype(value), float"),
        body_too=True,
    ),
    SyclHeaderEdit(
        "explicit_vector_swizzle_removed",
        "select_lanes",
        """template <class Vec, class Permutation>
inline auto select_lanes(Vec value, Permutation) {
    return value.template swizzle<Permutation::first, Permutation::second>();
}
""",
        """template <class Vec>
inline auto select_lanes(Vec value) {
    return value.template swizzle<1, 0>();
}
""",
        """
struct YX { static constexpr int first = 1, second = 0; };
void test_swizzle(sycl::queue &q, int *out) {
    q.single_task([=] {
        auto pair = select_lanes(sycl::vec<int, 4>(1, 2, 3, 4), YX{});
        sycl::vec<int, 2> value = pair;
        *out = value[0] + value[1];
    });
}
""",
        (_PARAMS,),
        ("sycl::vec<int, 4>(1, 2, 3, 4), YX{}", "sycl::vec<int, 4>(1, 2, 3, 4)"),
    ),
    SyclHeaderEdit(
        "device_copyable_opt_in_withdrawn",
        "is_device_copyable<DevicePayload>",
        _DEVICE_COPYABLE.replace("TRAIT", "true"),
        _DEVICE_COPYABLE.replace("TRAIT", "false"),
        """
template <typename T>
void launch(sycl::queue &q, T value, int *out) {
    static_assert(sycl::is_device_copyable_v<T>,
                  "is_device_copyable<DevicePayload> opt-in withdrawn");
    q.single_task([=] { *out = static_cast<int>(value); }).wait_and_throw();
}
void use_capture(sycl::queue &q, int *out) {
    launch(q, DevicePayload{7}, out);
}
""",
        ("type_base_changed",),
        ("launch(q, DevicePayload{7}, out)", "launch(q, 7, out)"),
        expected_verdict="BREAKING",
    ),
    SyclHeaderEdit(
        "sampled_image_parameter_rank_changed",
        "sampled_pixel_count",
        _SAMPLED_IMAGE.replace("RANK", "2"),
        _SAMPLED_IMAGE.replace("RANK", "3"),
        """
unsigned count_pixels(const sycl::sampled_image<2> &image) {
    return sampled_pixel_count(image);
}
""",
        (_PARAMS,),
        ("sycl::sampled_image<2>", "sycl::sampled_image<3>"),
    ),
    SyclHeaderEdit(
        "host_unsampled_image_accessor_mode_changed",
        "read_host_pixel",
        _HOST_IMAGE.replace("ACCESS_MODE", "1024"),  # read
        _HOST_IMAGE.replace("ACCESS_MODE", "1026"),  # read_write
        """
sycl::int4 read_pixel(
    const sycl::host_unsampled_image_accessor<sycl::int4, 1, sycl::access_mode::read> &image) {
    return read_host_pixel(image);
}
""",
        (_PARAMS,),
        ("sycl::access_mode::read>", "sycl::access_mode::read_write>"),
    ),
    SyclHeaderEdit(
        "image_sampler_filter_parameter_withdrawn",
        "choose_image_sampler",
        """template <class Sampler, class Filter, class Addressing, class Coordinates>
inline Sampler choose_image_sampler(Addressing addressing, Coordinates coordinates, Filter filter) {
    return Sampler{addressing, coordinates, filter};
}
""",
        """template <class Sampler, class Filter, class Addressing, class Coordinates>
inline Sampler choose_image_sampler(Addressing addressing, Coordinates coordinates) {
    return Sampler{addressing, coordinates, Filter::nearest};
}
""",
        """
sycl::image_sampler choose_sampler() {
    return choose_image_sampler<sycl::image_sampler, sycl::filtering_mode>(
        sycl::addressing_mode::clamp_to_edge, sycl::coordinate_normalization_mode::unnormalized,
        sycl::filtering_mode::linear);
}
""",
        (_PARAMS,),
        (
            "sycl::coordinate_normalization_mode::unnormalized,\n        sycl::filtering_mode::linear)",
            "sycl::coordinate_normalization_mode::unnormalized)",
        ),
    ),
    SyclHeaderEdit(
        "stream_work_item_buffer_parameter_withdrawn",
        "make_kernel_stream",
        _STREAM,
        _STREAM.replace(", unsigned per_item", "").replace(
            "total, per_item", "total, 64"
        ),
        """
void report(sycl::queue &q) {
    q.submit([](sycl::handler &h) {
        auto output = make_kernel_stream<sycl::stream>(h, 1024, 32);
        h.single_task([=] { output << 7; });
    });
}
""",
        (_PARAMS,),
        (
            "make_kernel_stream<sycl::stream>(h, 1024, 32)",
            "make_kernel_stream<sycl::stream>(h, 1024)",
        ),
    ),
    SyclHeaderEdit(
        "buffer_accessor_mode_changed",
        "first_buffer_element",
        _BUFFER_ACCESSOR.replace("ACCESS_MODE", "1024"),  # read
        _BUFFER_ACCESSOR.replace("ACCESS_MODE", "1026"),  # read_write
        """
void fetch(sycl::queue &q, sycl::buffer<int, 1> &buffer, int *out) {
    q.submit([&](sycl::handler &h) {
        sycl::accessor<int, 1, sycl::access_mode::read> values(buffer, h);
        h.single_task([=] { *out = first_buffer_element(values); });
    });
}
""",
        (_PARAMS,),
        ("sycl::access_mode::read>", "sycl::access_mode::read_write>"),
    ),
    SyclHeaderEdit(
        "local_accessor_rank_changed",
        "local_extent",
        _LOCAL_ACCESSOR.replace("RANK", "1"),
        _LOCAL_ACCESSOR.replace("RANK", "2"),
        """
void extent(sycl::queue &q, unsigned *out) {
    q.submit([&](sycl::handler &h) {
        sycl::local_accessor<int, 1> values(sycl::range<1>(2), h);
        h.parallel_for(sycl::nd_range<1>(1, 1), [=](sycl::nd_item<1>) {
            *out = local_extent(values);
        });
    });
}
""",
        (_PARAMS,),
        (
            "sycl::local_accessor<int, 1> values(sycl::range<1>(2), h)",
            "sycl::local_accessor<int, 2> values(sycl::range<2>(1, 2), h)",
        ),
    ),
    SyclHeaderEdit(
        "device_query_default_rank_changed",
        "device_local_limits",
        _DEVICE_INFO.replace("DEFAULT_RANK", "1"),
        _DEVICE_INFO.replace("DEFAULT_RANK", "2"),
        """
#include <type_traits>
std::size_t local_limit(const sycl::device &device) {
    auto limits = device_local_limits(device);
    static_assert(std::is_same_v<decltype(limits), sycl::range<1>>,
                  "device_local_limits return rank changed");
    return limits[0];
}
""",
        ("template_param_default_changed",),
        ("sycl::range<1>", "sycl::range<2>"),
    ),
    *(_atomic_capability_edit(owner) for owner in ("device", "context")),
    SyclHeaderEdit(
        "nd_range_default_rank_changed",
        "make_tiles",
        _TILE_RANGE.replace("DEFAULT_RANK", "1"),
        _TILE_RANGE.replace("DEFAULT_RANK", "2"),
        """
template <int Rank>
void submit_tiles(sycl::queue &q, int *out) {
    const auto global = [] {
        if constexpr (Rank == 1) return sycl::range<1>(4);
        else return sycl::range<2>(2, 2);
    }();
    const auto local = [] {
        if constexpr (Rank == 1) return sycl::range<1>(2);
        else return sycl::range<2>(1, 2);
    }();
    q.parallel_for(make_tiles(global, local), [=](sycl::nd_item<Rank> item) {
        out[item.get_global_linear_id()] = 1;
    });
}
void use_tiles(sycl::queue &q, int *out) {
    submit_tiles<1>(q, out);
}
""",
        ("template_param_default_changed",),
        ("submit_tiles<1>(q, out)", "submit_tiles<2>(q, out)"),
    ),
    SyclHeaderEdit(
        "command_group_second_dependency_required",
        "schedule_after",
        """template <class Handler, class Event>
inline void schedule_after(Handler &h, const Event &producer) {
    h.depends_on(producer);
}
""",
        """template <class Handler, class Event>
inline void schedule_after(Handler &h, const Event &producer, const Event &other) {
    h.depends_on(producer);
    h.depends_on(other);
}
""",
        """
void order_commands(sycl::queue &q, int *p) {
    auto producer = q.single_task([=] { p[0] = 1; });
    auto other = q.single_task([=] { p[1] = 2; });
    q.submit([&](sycl::handler &h) {
        schedule_after(h, producer);
        h.single_task([=] { p[2] = p[0]; });
    }).wait_and_throw();
}
""",
        (_PARAMS,),
        ("schedule_after(h, producer)", "schedule_after(h, producer, other)"),
    ),
)


_ACPP_HEADER_CONTEXT = """#if !defined(__ACPP__) || !defined(__ACPP_ENABLE_LLVM_SSCP_TARGET__)
#error AdaptiveCpp generic frontend context is required
#endif
"""


def _acpp_header(header: str) -> str:
    return _ACPP_HEADER_CONTEXT + (
        header.replace(
            "namespace sycl { inline namespace _V1",
            "namespace hipsycl { namespace sycl",
        ).replace("sycl::", "hipsycl::sycl::")
    )


def _acpp_multi_ptr_header(header: str, before: int, after: int) -> str:
    # AdaptiveCpp uses a different enum base type and address-space values.
    return (
        _acpp_header(header)
        .replace("enum class decorated : int", "enum class decorated : char")
        .replace(f"address_space>({before})", f"address_space>({after})")
    )


_ACPP_MULTI_PTR_SPACES = {
    "multi_ptr_address_space_changed": (3, 1),  # local_space
    "multi_ptr_return_space_changed": (4, 4),  # generic_space
    "multi_ptr_decoration_changed": (1, 0),  # global_space
    "multi_ptr_return_element_const_added": (1, 0),  # global_space
    "multi_ptr_return_element_const_respelling": (1, 0),  # global_space
    "multi_ptr_generic_narrowing_target_changed": (3, 1),  # local_space
}


def _acpp_atomic_ref_header(header: str) -> str:
    # AdaptiveCpp adds a defaulted SFINAE parameter to the class template.
    return (
        _acpp_header(header)
        .replace(
            "access::address_space Space>\n",
            "access::address_space Space, class Enable>\n",
        )
        .replace("address_space>(1)> &value", "address_space>(0), void> &value")
        .replace("address_space>(4)> &value", "address_space>(4), void> &value")
        .replace("memory_order>(4)", "memory_order>(3)")  # acq_rel
    )


_ATOMIC_REF_TYPE_EDITS = {
    "atomic_ref_default_order_changed",
    "atomic_ref_default_scope_changed",
    "atomic_ref_address_space_changed",
}
# The AdaptiveCpp vec implementation has a defaulted storage parameter. Spell
# out the storage so the declaration can stand alongside the installed SDK.
_ACPP_VEC = _acpp_header("""namespace sycl { inline namespace _V1 {
namespace detail { template <class T, int N> class vec_storage; }
template <class T, int N, class Storage> class vec;
}}
template <class T>
inline T first_lane(sycl::vec<T, WIDTH, sycl::detail::vec_storage<T, WIDTH>> value) {
    return value[0];
}
""")
_ACPP_DATA_TYPES = {
    "marray_return_extent_changed": _acpp_header(_MARRAY),
    "vec_parameter_width_changed": _ACPP_VEC,
}

_ACPP_BUFFER_ACCESSOR = _acpp_header("""namespace sycl { inline namespace _V1 {
enum class access_mode : int;
enum class target : int;
enum class accessor_variant : int;
template <class T, int D, access_mode M, target G, accessor_variant P> class accessor;
}}
template <class T, sycl::target Target, sycl::accessor_variant Placeholder>
inline T first_buffer_element(sycl::accessor<T, 1, static_cast<sycl::access_mode>(ACCESS_MODE),
                                             Target, Placeholder> values) {
    return values[0];
}
""")
_ACPP_DEVICE_INTERFACES = {
    "device_copyable_opt_in_withdrawn": (
        _acpp_header(_DEVICE_COPYABLE).replace("TRAIT", "true"),
        _acpp_header(_DEVICE_COPYABLE).replace("TRAIT", "false"),
    ),
    "buffer_accessor_mode_changed": (
        _ACPP_BUFFER_ACCESSOR.replace("ACCESS_MODE", "0"),  # read
        _ACPP_BUFFER_ACCESSOR.replace("ACCESS_MODE", "2"),  # read_write
    ),
    "local_accessor_rank_changed": (
        _acpp_header(_LOCAL_ACCESSOR).replace("RANK", "1"),
        _acpp_header(_LOCAL_ACCESSOR).replace("RANK", "2"),
    ),
    "device_query_default_rank_changed": (
        _acpp_header(_DEVICE_INFO).replace("DEFAULT_RANK", "1"),
        _acpp_header(_DEVICE_INFO).replace("DEFAULT_RANK", "2"),
    ),
    "nd_range_default_rank_changed": (
        _acpp_header(_TILE_RANGE).replace("DEFAULT_RANK", "1"),
        _acpp_header(_TILE_RANGE).replace("DEFAULT_RANK", "2"),
    ),
}

ACPP_HEADER_EDITS = (
    (
        _legacy_queue_alias_edit(adaptive=True),
        *(queue_alias_edit(adaptive=True, retarget=change) for change in (False, True)),
    )
    + tuple(
        replace(
            edit,
            old=_acpp_multi_ptr_header(edit.old, 1, 0),  # global_space
            new=_acpp_multi_ptr_header(edit.new, *_ACPP_MULTI_PTR_SPACES[edit.name]),
        )
        for edit in HEADER_EDITS
        if edit.name in _ACPP_MULTI_PTR_SPACES
    )
    + tuple(
        replace(
            edit,
            old=_ACPP_DATA_TYPES[edit.name].replace("WIDTH", "4"),
            new=_ACPP_DATA_TYPES[edit.name].replace("WIDTH", "8"),
        )
        for edit in HEADER_EDITS
        if edit.name in _ACPP_DATA_TYPES
    )
    + tuple(
        replace(
            edit,
            old=_acpp_atomic_ref_header(edit.old),
            new=_acpp_atomic_ref_header(edit.new),
        )
        for edit in HEADER_EDITS
        if edit.name in _ATOMIC_REF_TYPE_EDITS
    )
    + tuple(
        edit
        for edit in HEADER_EDITS
        if edit.name
        in (
            "half_result_promoted_to_float",
            "explicit_vector_swizzle_removed",
            "command_group_second_dependency_required",
            "sub_group_peer_lane_parameter_withdrawn",
            "group_barrier_scope_parameter_withdrawn",
            "atomic_fence_scope_parameter_withdrawn",
            "atomic_ref_compare_exchange_failure_order_withdrawn",
        )
    )
    + tuple(
        replace(
            edit,
            old=_ACPP_DEVICE_INTERFACES[edit.name][0],
            new=_ACPP_DEVICE_INTERFACES[edit.name][1],
        )
        for edit in HEADER_EDITS
        if edit.name in _ACPP_DEVICE_INTERFACES
    )
    + _PORTABLE_VECTOR_BUILTIN_EDITS
    + _RUNTIME_INTERFACE_EDITS
)


def _compile(toolchain: SyclToolchain, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        toolchain.command("-std=c++17", *args),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def judge_header(
    edit: SyclHeaderEdit, root: Path, toolchain: SyclToolchain
) -> list[str]:
    """Validate an API edit against the checker and a compiler acceptance test."""
    from abiforge.checkers.abicheck import CHECKER, round_trip_snapshot, snapshot

    library = root / "libheader.so"
    provider = root / "provider.cpp"
    declaration = 'extern "C" int campaign_anchor()'
    provider.write_text(declaration + " { return 1; }\n")
    built = _compile(toolchain, "-shared", "-fPIC", str(provider), "-o", str(library))
    if built.returncode:
        return [f"provider failed to build: {built.stderr[-2000:]}"]

    expected = set(edit.expected)
    # A client compiles against another body.
    accepts = {"old": True, "new": expected <= {_BODY}}
    contexts = ("host", "device") if edit.device_only else ("host",)
    snapshots = {context: {} for context in contexts}
    problems = []
    client = '#include <sycl/sycl.hpp>\n#include "api.hpp"\n' + edit.client
    for side, body in (("old", edit.old), ("new", edit.new)):
        directory = root / side
        directory.mkdir()
        header = directory / "api.hpp"
        header.write_text(declaration + ";\n" + body)
        source = directory / "client.cpp"
        source.write_text(client)
        compiled = _compile(toolchain, "-fsyntax-only", str(source))
        if (compiled.returncode == 0) != accepts[side]:
            problems.append(f"{side} client acceptance: {compiled.stderr[-2000:]}")
        elif not accepts[side] and edit.subject not in compiled.stderr:
            problems.append(
                f"client failed outside the edited API: {compiled.stderr[-2000:]}"
            )
        for context in contexts:
            evidence = snapshot(
                library,
                [header],
                version=side,
                is_cxx=True,
                backend="clang",
                gcc_options=shlex.join((*toolchain.flags, "-std=c++17")),
                compiler=toolchain.cxx,
                frontend_context=context,
            )
            snapshots[context][side] = (
                round_trip_snapshot(evidence, directory / f"{context}.json")
                if edit.persist
                else evidence
            )
    if edit.client_edit is not None:
        old_call, new_call = edit.client_edit
        updated = root / "new" / "updated_client.cpp"
        updated.write_text(client.replace(old_call, new_call, 1))
        compiled = _compile(toolchain, "-fsyntax-only", str(updated))
        if compiled.returncode:
            problems.append(f"updated client failed: {compiled.stderr[-2000:]}")

    if edit.device_only:
        host = CHECKER.judge(snapshots["host"]["old"], snapshots["host"]["new"])
        if host.verdict != "NO_CHANGE":
            problems.append(
                f"device-only edit reported in the host projection: {host.verdict}"
            )
    chosen = snapshots["device" if edit.device_only else "host"]
    result = CHECKER.judge(chosen["old"], chosen["new"])
    kinds = {kind.lower() for kind in result.kinds}
    symbol = edit.finding_symbol or edit.subject
    actual = {
        finding.kind.lower()
        for finding in result.findings
        if finding.symbol == symbol or finding.symbol.startswith(f"{symbol}(")
    }
    if edit.body_too:
        actual.discard(_BODY)
    verdict = edit.expected_verdict or ("API_BREAK" if expected else "NO_CHANGE")
    if actual != expected or result.verdict != verdict:
        problems.append(
            f"{edit.subject}: {result.verdict} {sorted(actual)} "
            f"!= {verdict} {sorted(expected)}"
        )
    record(
        toolchain,
        edit.name,
        expected=expected,
        kinds=kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return problems
