// Bindless images with the DPC++ 2026.2 layouts. See sycl.hpp.
#pragma once
#include <sycl/sycl.hpp>

namespace sycl {
inline namespace _V1 {
enum class image_channel_type : unsigned int { fp32 = 14 };
enum class coordinate_normalization_mode : unsigned int { normalized, unnormalized };
enum class filtering_mode : unsigned int { nearest, linear };
namespace ext::oneapi::experimental {
enum class image_type : unsigned int { standard = 0, mipmap = 1, array = 2, cubemap = 3, gather = 4 };
enum class cubemap_filtering_mode : unsigned int { disjointed, seamless };
enum class external_semaphore_handle_type { opaque_fd = 0, win32_nt_handle = 1 };
struct image_descriptor {
    // The initializer makes it a class whose tail padding a derived class reuses.
    std::size_t width{0}, height, depth;
    unsigned int num_channels;
    image_channel_type channel_type;
    image_type type;
    unsigned int num_levels;
    unsigned int array_size;
};
struct image_mem_handle { std::uint64_t raw_handle; };
struct sampled_image_handle { std::uint64_t raw_handle; };
struct unsampled_image_handle { std::uint64_t raw_handle; };
struct bindless_image_sampler {
    addressing_mode addressing[3];
    coordinate_normalization_mode coordinate;
    filtering_mode filtering, mipmap_filtering;
    float min_mipmap_level_clamp, max_mipmap_level_clamp, max_anisotropy;
    cubemap_filtering_mode cubemap_filtering;
};
struct external_mem { void *raw_handle; };
struct external_semaphore {
    void *raw_handle;
    external_semaphore_handle_type handle_type;
};
class image_mem : sycl::detail::handle<2> {};
}
}
}
