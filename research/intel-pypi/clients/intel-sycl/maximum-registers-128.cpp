#include <sycl/sycl.hpp>

using Property = sycl::ext::intel::experimental::maximum_registers_key::value_t<128>;
static_assert(sycl::ext::oneapi::experimental::detail::PropertyMetaInfo<Property>::value == 128);
