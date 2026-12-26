// Compile-time property lists with the DPC++ 2026.2 names. See sycl/sycl.hpp.
#pragma once
#include <sycl/sycl.hpp>

namespace sycl {
inline namespace _V1 {
namespace ext::oneapi::experimental {
using empty_properties_t = properties<detail::properties_type_list<>>;
}
}
}
