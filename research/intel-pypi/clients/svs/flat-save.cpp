#include <svs/index/flat/flat.h>
using Index = svs::index::flat::FlatIndex<svs::data::SimpleData<float>, svs::distance::DistanceL2>;
void save_index(const Index& index, const std::filesystem::path& path) { index.save(path); }
