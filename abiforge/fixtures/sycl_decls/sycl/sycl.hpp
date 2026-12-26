// SYCL 2020 host declarations with the DPC++ 2026.2 names, sizes and copy traits.
//
// A host compiler without a SYCL SDK builds public interfaces against this file.
// Mangled names, sizes, tail padding and the way a result is returned equal the
// SDK's; the SYCL lane compares all of them (abiforge/run/sycl_host_slots.py, `sdk` lane). Nothing here
// can run: member functions, conversions and runtime behavior are left out.
#pragma once
#include <cstddef>
#include <cstdint>
#include <type_traits>

namespace sycl {
inline namespace _V1 {
namespace detail {
// A handle that owns shared state: copied and destroyed through its class.
template <std::size_t Words> struct handle {
    handle();
    handle(const handle &);
    handle &operator=(const handle &);
    ~handle();
    void *words[Words];
};
template <class T> class aligned_allocator;
constexpr std::size_t accessor_words(int rank) { return rank == 1 ? 4 : 1 + 3 * rank; }
constexpr std::size_t vector_lanes(int lanes) { return lanes == 3 ? 4 : lanes; }
}

enum class backend : char { host, opencl, ext_oneapi_level_zero, ext_oneapi_cuda, all };
enum class aspect { cpu = 1, gpu = 2, fp16 = 5, fp64 = 6 };
enum class memory_order : int { relaxed = 0, acquire = 1, release = 3, acq_rel = 4, seq_cst = 5 };
enum class memory_scope : int { work_item = 0, sub_group = 1, work_group = 2, device = 3, system = 4 };
enum class bundle_state : char { input = 0, object = 1, executable = 2 };
enum class addressing_mode : unsigned int { mirrored_repeat, repeat, clamp_to_edge, clamp, none };
enum class image_target : unsigned int { device, host_task };
namespace access {
enum class target { global_buffer = 2014, local = 2016, host_buffer = 2018, device = 2014, host_task = 2021 };
enum class mode { read = 1024, write = 1025, read_write = 1026 };
enum class placeholder { false_t = 0, true_t = 1 };
enum class address_space : int {
    private_space = 0, global_space = 1, constant_space = 2, local_space = 3, generic_space = 4
};
enum class decorated : int { no = 0, yes = 1, legacy = 2 };
}
using access_mode = access::mode;
using target = access::target;
namespace usm { enum class alloc { host = 0, device = 1, shared = 2, unknown = 3 }; }
namespace info {
enum class device_type : std::uint32_t { cpu, gpu, accelerator, custom, automatic, host, all };
enum class event_command_status : std::int32_t { submitted = 2, running = 1, complete = 0, ext_oneapi_unknown = -1 };
enum class partition_property : std::intptr_t { no_partition = 0 };
enum class partition_affinity_domain : std::intptr_t { not_applicable = 0 };
enum class local_mem_type : int { none, local, global };
enum class fp_config : std::uint32_t { denorm = 1 };
}

class queue : detail::handle<2> {};
class device : detail::handle<1> {};
class context : detail::handle<2> {};
class platform : detail::handle<2> {};
class event : detail::handle<2> {};
class kernel : detail::handle<2> {};
class kernel_id : detail::handle<2> {};
class property_list : detail::handle<4> {};
class exception_list : detail::handle<3> {};
class stream : detail::handle<18> {};
class interop_handle : detail::handle<6> {};
class sampler : detail::handle<2> {};
class handler : detail::handle<22> {
    handler(const handler &) = delete;
};
class kernel_handler { void *words[1]; };
class image_sampler { unsigned int words[3]; };

namespace detail::half_impl { class half { std::uint16_t bits; }; }
using half = detail::half_impl::half;
namespace ext::oneapi {
enum class peer_access { access_supported = 0, atomics_supported = 1 };
class bfloat16 { std::uint16_t bits; };
template <class... Properties> class accessor_property_list {};
namespace experimental {
namespace detail { template <class... Properties> struct properties_type_list; }
template <class List> class properties {};
template <class T, class List = properties<detail::properties_type_list<>>>
class device_global : sycl::detail::handle<1> { T value; };
}
}

inline constexpr std::size_t dynamic_extent = SIZE_MAX;
template <class T, std::size_t Extent = dynamic_extent> class span { T *data; };
template <class T> class span<T, dynamic_extent> { T *data; std::size_t count; };

template <class T> using buffer_allocator = detail::aligned_allocator<T>;
template <class T, int Rank = 1, class Allocator = buffer_allocator<std::remove_const_t<T>>,
          class Enable = void>
class buffer : detail::handle<3 + Rank> { int rank; };
template <class T, int Rank = 1, access_mode Mode = access_mode::read_write,
          target Target = target::device,
          access::placeholder Placeholder = access::placeholder::false_t,
          class Properties = ext::oneapi::accessor_property_list<>>
class accessor : detail::handle<detail::accessor_words(Rank)> {};
template <class T, int Rank = 1, access_mode Mode = access_mode::read_write>
class host_accessor : detail::handle<detail::accessor_words(Rank)> {};
template <class T, int Rank = 1>
class local_accessor : detail::handle<detail::accessor_words(Rank)> {};
template <class T, access::address_space Space,
          access::decorated Decorated = access::decorated::legacy>
class multi_ptr { T *pointer; };
template <class T, access::decorated Decorated = access::decorated::legacy>
using global_ptr = multi_ptr<T, access::address_space::global_space, Decorated>;

template <int Rank = 1> class range { std::size_t extents[Rank]; };
template <int Rank = 1> class id { std::size_t indices[Rank]; };
template <int Rank = 1> class nd_range { std::size_t extents[3 * Rank]; };
template <int Rank = 1, bool WithOffset = true> class item { std::size_t values[(WithOffset ? 3 : 2) * Rank]; };
template <int Rank = 1> class nd_item {};
template <int Rank = 1> class h_item { std::size_t values[6 * Rank]; };
template <int Rank = 1> class group { std::size_t values[4 * Rank]; };
class sub_group {};

template <class T, int Lanes>
class alignas(sizeof(T) * detail::vector_lanes(Lanes)) vec { T lanes[detail::vector_lanes(Lanes)]; };
using float4 = vec<float, 4>;
template <class T, std::size_t Count> class marray { T values[Count]; };

template <bundle_state State> class kernel_bundle : detail::handle<2> {};
template <bundle_state State = bundle_state::executable> class device_image : detail::handle<2> {};
template <class T> class specialization_id {
public:
    template <class... Args> explicit constexpr specialization_id(Args &&...args)
        : value(static_cast<Args &&>(args)...) {}
private:
    specialization_id(const specialization_id &) = delete;
    T value;
};
using image_allocator = detail::aligned_allocator<unsigned char>;
template <int Rank = 1, class Allocator = image_allocator> class image : detail::handle<2> {};
template <int Rank = 1, class Allocator = image_allocator> class unsampled_image : detail::handle<2> {};
template <int Rank = 1, class Allocator = image_allocator> class sampled_image : detail::handle<2> {};
template <class T, int Rank, access_mode Mode, image_target Target = image_target::device>
class unsampled_image_accessor : detail::handle<2> {};
template <class T, int Rank, image_target Target = image_target::device>
class sampled_image_accessor : detail::handle<2> {};
template <class T, int Rank = 1, access_mode Mode = access_mode::read_write>
class host_unsampled_image_accessor : detail::handle<2> {};
template <class T, int Rank = 1> class host_sampled_image_accessor : detail::handle<2> {};
template <class T, memory_order Order, memory_scope Scope,
          access::address_space Space = access::address_space::generic_space>
class atomic_ref : detail::handle<1> {};
template <class T, usm::alloc Kind, std::size_t Alignment = 0>
class usm_allocator : detail::handle<7> {
public:
    using value_type = T;
    template <class U> struct rebind { using other = usm_allocator<U, Kind, Alignment>; };
    T *allocate(std::size_t count);
    void deallocate(T *pointer, std::size_t count);
};
}
}
