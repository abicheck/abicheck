#include <svs/leanvec/leanvec.h>

using Data = svs::data::SimpleData<float, 4>;
using Pool = svs::threads::SequentialThreadPool;

static_assert(svs::data::ImmutableMemoryDataset<Data>);
static_assert(svs::threads::ThreadPool<Pool>);
