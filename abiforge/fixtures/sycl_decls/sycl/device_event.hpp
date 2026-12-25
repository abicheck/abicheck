// The device event with the DPC++ 2026.2 layout. See sycl.hpp.
#pragma once
#include <sycl/sycl.hpp>

namespace sycl {
inline namespace _V1 {
class device_event { void *event; };
}
}
