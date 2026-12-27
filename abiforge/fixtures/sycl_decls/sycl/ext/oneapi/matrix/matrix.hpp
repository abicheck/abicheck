// Joint matrices with the DPC++ 2026.2 host layout. See sycl/sycl.hpp.
#pragma once
#include <sycl/sycl.hpp>

namespace sycl {
inline namespace _V1 {
namespace ext::oneapi::experimental::matrix {
enum class use { a, b, accumulator };
enum class layout { row_major = 0, col_major = 1, ext_intel_packed = 2, dynamic = 3 };
template <typename Group, typename T, use Use, std::size_t Rows, std::size_t Cols,
          layout Layout = layout::dynamic>
struct joint_matrix {
    joint_matrix();
};
}
}
}
