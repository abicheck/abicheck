// SYCL 2020 errors with the DPC++ 2026.2 layout. See sycl.hpp.
#pragma once
#include <exception>
#include <memory>
#include <system_error>
#include <sycl/sycl.hpp>

namespace sycl {
inline namespace _V1 {
namespace detail { class string; }
enum class errc : unsigned int { success = 0, runtime = 1, kernel = 2, accessor = 3, nd_range = 4 };
class exception : public virtual std::exception {
public:
    virtual ~exception();
    const char *what() const noexcept final;

private:
    std::shared_ptr<detail::string> message;
    int error;
    std::shared_ptr<context> owner;
    std::error_code code;
};
}
}
