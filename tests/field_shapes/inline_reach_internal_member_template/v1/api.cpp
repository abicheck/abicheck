#include "api.h"

namespace api {
template <typename Policy, typename Data>
void table::init_impl(const Policy&, const Data*, int count) {
    count_ = count;
}
template void table::init_impl(const detail::default_host_policy&, const float*, int);
template void table::init_impl(const detail::default_host_policy&, const double*, int);
} // namespace api
