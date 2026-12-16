#include <sycl/sycl.hpp>

using Property = sycl::ext::intel::experimental::maximum_registers_key::value_t<193>;
static_assert(sycl::ext::oneapi::experimental::detail::PropertyMetaInfo<Property>::value == 193);
