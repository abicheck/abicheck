#include <fmt/format.h>

char* write_left(char* buffer) {
    return fmt::detail::write_padded<char, fmt::align::left>(
        buffer, fmt::format_specs{}, 0, 0, [](char* ptr) { return ptr; });
}
