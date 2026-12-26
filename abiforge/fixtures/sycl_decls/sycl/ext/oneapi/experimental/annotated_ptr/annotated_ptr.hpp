// Annotated pointers with the DPC++ 2026.2 layouts. See sycl.hpp.
#pragma once
#include <sycl/ext/oneapi/properties.hpp>

namespace sycl {
inline namespace _V1 {
namespace ext::oneapi::experimental {
template <typename T, typename List = empty_properties_t> class annotated_ref {
    annotated_ref(const annotated_ref &) = delete;
    T *pointer;
};
template <typename T, typename List = empty_properties_t> class annotated_ptr { T *pointer; };
}
}
}
