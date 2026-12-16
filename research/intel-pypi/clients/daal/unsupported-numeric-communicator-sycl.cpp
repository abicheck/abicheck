#include <oneapi/dal/spmd/communicator.hpp>

namespace spmd = oneapi::dal::preview::spmd;

struct unsupported_backend {};

auto make_unsupported_communicator(sycl::queue& queue, std::int64_t handle) {
    return spmd::make_communicator<unsupported_backend>(queue, handle);
}
