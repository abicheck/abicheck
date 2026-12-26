// The SDK declarations that a device interface adds to fixtures/sycl_decls:
// the property list of a device global that lives in its image.
#pragma once
#include "../../sycl_decls/sycl/sycl.hpp"

namespace sycl { inline namespace _V1 { namespace ext::oneapi::experimental {
struct device_image_scope_key {};
inline constexpr device_image_scope_key device_image_scope;
template <class... Ts> class properties<detail::properties_type_list<Ts...>> {
public:
  constexpr properties(Ts...) {}
};
template <class... Ts>
properties(Ts...) -> properties<detail::properties_type_list<Ts...>>;
}}}
