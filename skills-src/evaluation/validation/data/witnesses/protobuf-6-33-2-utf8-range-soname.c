// SPDX-License-Identifier: Apache-2.0

// Build with the conda package's include directory and link its exact
// libutf8_range.so.33.2.0. Run the unchanged client with the older package's
// lib directory on LD_LIBRARY_PATH, then with only the newer package's.
// The newer package requires relinking or an alias for the old SONAME.
#include <utf8_range.h>

int main(void) {
    const char text[] = "protobuf";
    return utf8_range_IsValid(text, sizeof text - 1) ? 0 : 1;
}
