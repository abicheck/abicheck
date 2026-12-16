#include <svs/index/flat/flat.h>
using Index = svs::index::flat::FlatIndex<svs::data::SimpleData<float>, svs::distance::DistanceL2>;
size_t index_size(const Index& index) { return index.size(); }
