// The one alias that needs <functional>: its own file here, as in the DPC++ SDK.
#pragma once
#include <functional>
#include <sycl/sycl.hpp>
namespace sycl {
inline namespace _V1 {
using async_handler = std::function<void(sycl::exception_list)>;
}
}
