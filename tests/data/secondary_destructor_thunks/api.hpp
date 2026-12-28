// SPDX-License-Identifier: Apache-2.0
#include <cstddef>

struct P { virtual ~P(); };
struct R { virtual ~R(); };
#ifdef VIRTUAL_SECONDARY
struct D final : P, virtual R {
#else
struct D final : P, R {
#endif
    ~D() override;
    static void operator delete(void*, std::size_t) noexcept;
};

extern "C" R* make_placement();
extern "C" R* make_secondary();
extern "C" P* make_primary();
extern "C" void release_placement();
extern "C" void reset_trace();
extern "C" unsigned long trace();
extern "C" std::size_t deletion_size();
extern "C" bool complete_address_freed();

#ifdef VCALL_WITNESS
extern "C" R* make_adjustment_pair();
extern "C" bool release_adjustment_pair(unsigned destroyed);
extern "C" unsigned adjustment_receiver();
#endif
