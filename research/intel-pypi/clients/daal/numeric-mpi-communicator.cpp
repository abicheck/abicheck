#include <oneapi/dal/spmd/mpi/communicator.hpp>

namespace spmd = oneapi::dal::preview::spmd;

auto make_mpi_communicator(std::int64_t handle) {
    return spmd::make_communicator<spmd::backend::mpi>(handle);
}
