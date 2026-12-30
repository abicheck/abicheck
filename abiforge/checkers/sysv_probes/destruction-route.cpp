// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
int main(int argc, char**) {
    reset();
    if (argc > 1) {
        Base* object = make_placement();
        object->~Base();
    } else {
        delete make_owned();
    }
    std::printf("%lu %lu\n", trace(), deletion_size());
    drain();
}
