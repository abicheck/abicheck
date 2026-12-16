#if defined(ONEDAL_PROBE_HDBSCAN_FLOAT) || defined(ONEDAL_PROBE_HDBSCAN_INT)
#include <oneapi/dal/algo/hdbscan.hpp>

#ifdef ONEDAL_PROBE_HDBSCAN_FLOAT
using Scalar = float;
#else
using Scalar = int;
#endif
using Descriptor = oneapi::dal::hdbscan::descriptor<Scalar>;
#else
#include <oneapi/dal/algo/dbscan.hpp>

using Descriptor = oneapi::dal::dbscan::descriptor<float>;
#endif

static_assert(sizeof(Descriptor) > 0);
