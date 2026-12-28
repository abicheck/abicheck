// SPDX-License-Identifier: Apache-2.0
#include "api.hpp"
#include <cstdio>

int main() {
    reset_trace();
    make_adjustment_pair()->~R();
    const unsigned complete = adjustment_receiver();
    if (deletion_size() || !release_adjustment_pair(complete)) return 1;

    reset_trace();
    delete make_adjustment_pair();
    const unsigned deleting = adjustment_receiver();
    if (deletion_size() != sizeof(D) || !release_adjustment_pair(deleting)) return 2;

    std::printf("%u %u\n", complete, deleting);
}
