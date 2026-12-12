#include "api.h"

namespace api {
template <typename Policy, typename Data>
void table::init_impl(const Policy&, const Data*, long count) {
    count_ = count;
}
template void table::init_impl(const detail::default_host_policy&, const float*, long);
template void table::init_impl(const detail::default_host_policy&, const double*, long);
} // namespace api
