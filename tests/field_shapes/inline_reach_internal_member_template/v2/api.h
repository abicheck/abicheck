#pragma once
#define API __attribute__((visibility("default")))

namespace api {
namespace detail {
struct default_host_policy {};
} // namespace detail

// A public constructor template calls a private member template with an
// internal policy type; only the library's explicit instantiation of that
// member template is exported (oneDAL homogen_table::init_impl).
class API table {
public:
    template <typename Data>
    table(const Data* data, long count) {
        init_impl(detail::default_host_policy{}, data, count);
    }
    long count() const { return count_; }

private:
    template <typename Policy, typename Data>
    void init_impl(const Policy& policy, const Data* data, long count);
    long count_ = 0;
};
} // namespace api
