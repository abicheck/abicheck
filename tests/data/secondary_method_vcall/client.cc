// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <new>

int main() {
    void* storage = ::operator new(pair_size());
    const unsigned token = make_pair(storage)->token();
    cleanup(storage);
    ::operator delete(storage);
    std::printf("%u\n", token);
}
