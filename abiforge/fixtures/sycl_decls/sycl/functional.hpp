// SYCL 2020 function objects with the DPC++ 2026.2 names. See sycl.hpp.
#pragma once
#include <functional>

namespace sycl {
inline namespace _V1 {
template <typename T = void> using plus = std::plus<T>;
template <typename T = void> using multiplies = std::multiplies<T>;
template <typename T = void> struct minimum {};
template <typename T = void> struct maximum {};
}
}
