#include <fmt/format.h>

char* write_center(char* buffer) {
    return fmt::detail::write_padded<char, fmt::align::center>(
        buffer, fmt::format_specs{}, 0, 0, [](char* ptr) { return ptr; });
}
