// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cxxabi.h>
#include <dlfcn.h>

namespace {
using Guard = __cxxabiv1::__guard;
using Acquire = int (*)(Guard*);
Acquire real_acquire;
Guard* outer_guard;
enum class Phase { idle, owner, nested };
Phase phase;
bool peer;
int root_attempts, leaf_attempts, nested_result, distinct_nested_entries;

int leaf(unsigned slot) {
    ++leaf_attempts;
    return 70 + static_cast<int>(slot);
}

int root(unsigned slot) {
    ++root_attempts;
    phase = Phase::nested;
    nested_result = cached(peer ? 1 - slot : slot, leaf);
    phase = Phase::owner;
    return 100 + static_cast<int>(slot);
}
}

extern "C" int __cxa_guard_acquire(Guard* guard) {
    auto target = real_acquire ? real_acquire
                               : reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!target) std::abort();
    if (phase == Phase::owner) outer_guard = guard;
    if (phase == Phase::nested) {
        // A fixture failure must not invoke the runtime on a recursively owned guard.
        if (!outer_guard || guard == outer_guard) std::abort();
        ++distinct_nested_entries;
    }
    return target(guard);
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    peer = std::strcmp(argv[1], "peer") == 0;
    if (!peer && std::strcmp(argv[1], "same") != 0) return 2;
    const unsigned slot = std::strcmp(argv[2], "1") == 0;
    if (!slot && std::strcmp(argv[2], "0") != 0) return 2;
    real_acquire = reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!real_acquire) return 3;
    phase = Phase::owner;
    const int first = cached(slot, root);
    phase = Phase::idle;
    if (!outer_guard) return 4;
    const int leaf_during = leaf_attempts;
    const int same_after = cached(slot, root);
    const int peer_after = cached(1 - slot, leaf);
    std::printf("%u %d %d %d %d %d %d %d %d %d\n", slot, peer, first, nested_result,
                same_after, peer_after, root_attempts, leaf_during, leaf_attempts,
                distinct_nested_entries);
}
