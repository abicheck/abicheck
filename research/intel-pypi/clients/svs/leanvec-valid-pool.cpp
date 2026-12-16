#include <svs/leanvec/leanvec.h>

using Data = svs::data::SimpleData<float, 4>;
using Pool = svs::threads::SequentialThreadPool;

void probe(const Data& data, const std::vector<double>& means, Pool& pool) {
    svs::leanvec::compute_leanvec_matrix<4, 2>(data, means, pool, svs::lib::MaybeStatic<2>{});
}
