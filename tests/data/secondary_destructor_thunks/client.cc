// SPDX-License-Identifier: Apache-2.0
#include "api.hpp"
#include <cstdio>

int main() {
    reset_trace();
    R* object = make_placement();
    object->~R();
    const auto complete = trace();
    if (deletion_size() != 0 || complete_address_freed()) return 1;
    release_placement();

    reset_trace();
    delete make_secondary();
    const auto deleting = trace();
    if (deletion_size() != sizeof(D) || !complete_address_freed()) return 2;

    reset_trace();
    delete make_primary();
    if (deletion_size() != sizeof(D) || !complete_address_freed()) return 3;
    std::printf("%lu %lu %lu\n", complete, deleting, trace());
}
