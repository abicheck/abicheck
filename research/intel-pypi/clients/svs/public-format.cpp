#include <fmt/format.h>

char* format_public(char* buffer) { return fmt::format_to(buffer, "{:<8}", "x"); }
