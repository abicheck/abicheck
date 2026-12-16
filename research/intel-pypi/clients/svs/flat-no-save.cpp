#include <svs/index/flat/flat.h>
using Index = svs::index::flat::FlatIndex<svs::data::SimpleData<float>, svs::distance::DistanceL2>;
template<class T> concept HasSave = requires(const T& index, const std::filesystem::path& path) { index.save(path); };
static_assert(!HasSave<Index>);
