// SPDX-License-Identifier: Apache-2.0
#include <cstddef>

struct P { virtual ~P(); };
struct R { virtual unsigned token(); virtual ~R(); };
struct D final : P, virtual R {
    unsigned id;
    explicit D(unsigned value) : id(value) {}
    unsigned token() override;
    ~D() override;
};

extern "C" R* make_pair(void* storage);
extern "C" std::size_t pair_size();
extern "C" void cleanup(void* storage);
