// The filter selector with the DPC++ 2026.2 layout. See sycl.hpp.
#pragma once
#include <sycl/sycl.hpp>

namespace sycl {
inline namespace _V1 {
class device_selector {
public:
    virtual ~device_selector();
    virtual device select_device() const;
    virtual int operator()(const device &candidate) const = 0;
};
namespace ext::oneapi {
class filter_selector : public device_selector {
public:
    int operator()(const device &candidate) const override;
    device select_device() const override;

private:
    sycl::detail::handle<2> state;
};
}
}
}
