// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <new>

P::~P() {}
R::~R() {}
D::~D() {}
unsigned R::token() { return 0; }
unsigned D::token() { return id; }

static_assert(sizeof(D) == 24);

extern "C" R* make_pair(void* storage) {
    auto* bytes = static_cast<char*>(storage);
    new (bytes + sizeof(D)) D(202);
    return new (bytes) D(101);
}

extern "C" std::size_t pair_size() { return 2 * sizeof(D); }

extern "C" void cleanup(void* storage) {
    auto* bytes = static_cast<char*>(storage);
    reinterpret_cast<D*>(bytes)->D::~D();
    reinterpret_cast<D*>(bytes + sizeof(D))->D::~D();
}
