#include <oneapi/dal/spmd/communicator.hpp>

namespace spmd = oneapi::dal::preview::spmd;

struct unsupported_backend {};

auto make_unsupported_communicator(std::int64_t handle) {
    return spmd::make_communicator<unsupported_backend>(handle);
}
