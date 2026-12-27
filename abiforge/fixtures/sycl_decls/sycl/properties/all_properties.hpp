// SYCL 2020 properties with the DPC++ 2026.2 layouts. See sycl.hpp.
#pragma once
#include <sycl/sycl.hpp>

namespace sycl {
inline namespace _V1 {
namespace detail {
template <int Kind> class DataLessProperty {};
// A kind and a shared pointer.
template <int Kind> class PropertyWithData : handle<3> {};
}
namespace property {
class no_init : public detail::DataLessProperty<0> {};
namespace queue {
class in_order : public detail::DataLessProperty<1> {};
class enable_profiling : public detail::DataLessProperty<2> {};
}
namespace buffer {
class use_host_ptr : public detail::DataLessProperty<3> {};
class use_mutex : public detail::PropertyWithData<4> {};
}
}
}
}
