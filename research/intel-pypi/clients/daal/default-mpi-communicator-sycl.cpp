#include <oneapi/dal/spmd/mpi/communicator.hpp>

namespace spmd = oneapi::dal::preview::spmd;

auto make_default_mpi_communicator(sycl::queue& queue) {
    return spmd::make_communicator<spmd::backend::mpi>(queue);
}
