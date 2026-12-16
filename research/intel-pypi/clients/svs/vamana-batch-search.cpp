#include <svs/index/vamana/extensions.h>

using Data = svs::data::SimpleData<float, 4>;
using svs::QueryResultView;
using svs::index::vamana::extensions::per_thread_batch_search;
using svs::lib::DefaultPredicate;
using svs::threads::UnitRange;

template <typename D>
concept OriginalBatchSearch = requires(
    const D& data, int& buffer, int& scratch, QueryResultView<int>& result,
    UnitRange<size_t> indices, const int& search
) {
    per_thread_batch_search(data, buffer, scratch, data, result, indices, search);
};

template <typename D>
concept IndexedBatchSearch = requires(
    const D& data, int& buffer, int& scratch, QueryResultView<int>& result,
    UnitRange<size_t> indices, const int& search, const int& index,
    const DefaultPredicate& cancel
) {
    per_thread_batch_search(data, buffer, scratch, data, result, indices, search, index, cancel);
};

#if defined(SVS_EXPECT_ORIGINAL_BATCH_SEARCH)
static_assert(OriginalBatchSearch<Data>);
#elif defined(SVS_EXPECT_INDEXED_BATCH_SEARCH)
static_assert(IndexedBatchSearch<Data>);
#else
static_assert(OriginalBatchSearch<Data> || IndexedBatchSearch<Data>);
#endif
