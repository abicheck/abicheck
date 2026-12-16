#include <sycl/sycl.hpp>

using Property = sycl::ext::intel::experimental::maximum_registers_key::value_t<192>;
static_assert(sycl::ext::oneapi::experimental::detail::PropertyMetaInfo<Property>::value == 192);
