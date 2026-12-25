// Work-group memory with the DPC++ 2026.2 layouts. See sycl.hpp.
#pragma once
#include <sycl/ext/oneapi/properties.hpp>

namespace sycl {
inline namespace _V1 {
namespace ext::oneapi::experimental {
template <typename T, typename List = empty_properties_t> class work_group_memory {
    std::size_t bytes;
    void *pointer;
};
}
}
}
