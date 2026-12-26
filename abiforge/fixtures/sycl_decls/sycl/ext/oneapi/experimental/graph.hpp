// Command graphs with the DPC++ 2026.2 layouts. See sycl.hpp.
#pragma once
#include <sycl/ext/oneapi/properties.hpp>

namespace sycl {
inline namespace _V1 {
namespace ext::oneapi::experimental {
enum class graph_state { modifiable, executable };
enum class node_type { empty = 0, subgraph = 1, kernel = 2 };
template <graph_state State = graph_state::modifiable>
class command_graph : sycl::detail::handle<2> {};
class node : sycl::detail::handle<2> {};
template <typename T> class dynamic_parameter : sycl::detail::handle<2> {};
class dynamic_command_group : sycl::detail::handle<2> {};
template <typename T, typename List = empty_properties_t>
class dynamic_work_group_memory : sycl::detail::handle<4> {};
}
}
}
