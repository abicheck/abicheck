// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cxxabi.h>
#include <dlfcn.h>
#include <mutex>
#include <thread>
#include <utility>

namespace {
using Guard = __cxxabiv1::__guard;
using Acquire = int (*)(Guard*);
using Abort = void (*)(Guard*) noexcept;
Acquire real_acquire;
Abort real_abort;
thread_local unsigned caller;
std::mutex mutex;
std::condition_variable changed;
Guard* first_guard;
bool overlap, init_started, release_init;
int failure_budget, attempts, first_guard_aborts, guard_aborts;
struct InitializationFailure {};
struct Reader {
    bool entered_guard = false;
    bool finished = false;
    bool before_release = false;
    int guard_result = -1;
    int result = 0;
};
Reader readers[2];

int initialize() {
    std::unique_lock lock(mutex);
    const int attempt = ++attempts;
    init_started = true;
    changed.notify_all();
    if (overlap) changed.wait(lock, [] { return release_init; });
    if (attempt <= failure_budget) throw InitializationFailure{};
    return 73;
}
}

// Forward to libstdc++ after recording entry to the provider's actual guard.
extern "C" int __cxa_guard_acquire(Guard* guard) {
    auto target = real_acquire ? real_acquire
                               : reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!target) std::abort();
    if (caller == 1) {
        std::lock_guard lock(mutex);
        if (!first_guard) first_guard = guard;
    }
    if (caller >= 2) {
        auto& reader = readers[caller - 2];
        bool same_guard;
        {
            std::lock_guard lock(mutex);
            same_guard = guard == first_guard;
            if (same_guard) {
                reader.entered_guard = true;
                changed.notify_all();
            }
        }
        int acquired = target(guard);
        if (same_guard) reader.guard_result = acquired;
        return acquired;
    }
    return target(guard);
}

extern "C" void __cxa_guard_abort(Guard* guard) noexcept {
    auto target = real_abort ? real_abort
                             : reinterpret_cast<Abort>(dlsym(RTLD_NEXT, "__cxa_guard_abort"));
    if (!target) std::abort();
    if (caller != 0) {
        std::lock_guard lock(mutex);
        if (guard == first_guard) {
            ++guard_aborts;
            if (caller == 1) ++first_guard_aborts;
        }
    }
    target(guard);
}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const bool throws = std::strcmp(argv[1], "throws") == 0;
    const bool observe_abort = throws || std::strcmp(argv[1], "succeeds") == 0;
    const char* const budgets[] = {"0-failures", "1-failures", "2-failures"};
    int reader_count = 1;
    failure_budget = int(throws);
    for (int budget = 0; budget < 3; ++budget) {
        if (std::strcmp(argv[1], budgets[budget]) == 0) {
            reader_count = 2;
            failure_budget = budget;
        }
    }
    overlap = reader_count == 2 || observe_abort || std::strcmp(argv[1], "overlap") == 0;
    if (!overlap && std::strcmp(argv[1], "serial") != 0) return 2;
    real_acquire = reinterpret_cast<Acquire>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    real_abort = reinterpret_cast<Abort>(dlsym(RTLD_NEXT, "__cxa_guard_abort"));
    if (!real_acquire || !real_abort) return 3;
    release_init = !overlap;

    int first;
    std::thread owner([&] {
        caller = 1;
        first = cached(initialize);
        caller = 0;
    });
    if (overlap) {
        std::unique_lock lock(mutex);
        changed.wait(lock, [] { return init_started; });
    } else {
        owner.join();
    }
    std::thread waiters[2];
    for (int i = 0; i < reader_count; ++i) {
        waiters[i] = std::thread([i] {
            auto& reader = readers[i];
            caller = 2 + i;
            reader.result = cached(initialize);
            caller = 0;
            std::lock_guard lock(mutex);
            reader.before_release = !release_init;
            reader.finished = true;
            changed.notify_all();
        });
    }
    int requests_before_release = 0;
    if (overlap) {
        {
            std::unique_lock lock(mutex);
            changed.wait(lock, [reader_count] {
                for (int i = 0; i < reader_count; ++i)
                    if (!readers[i].entered_guard && !readers[i].finished) return false;
                return true;
            });
            for (int i = 0; i < reader_count; ++i)
                requests_before_release += int(readers[i].entered_guard);
            release_init = true;
        }
        changed.notify_all();
        owner.join();
    }
    for (int i = 0; i < reader_count; ++i) waiters[i].join();
    const int later = cached(initialize);
    if (reader_count == 2) {
        auto a = std::pair{readers[0].result, readers[0].guard_result};
        auto b = std::pair{readers[1].result, readers[1].guard_result};
        if (b < a) std::swap(a, b);
        std::printf("%d %d %d %d %d %d %d %d %d\n",
                    first, a.first, a.second, b.first, b.second,
                    later, attempts, guard_aborts, requests_before_release);
        return 0;
    }
    const auto& reader = readers[0];
    std::printf("%d %d %d %d %d %d", first, reader.result, later, attempts,
                reader.guard_result, reader.before_release);
    if (observe_abort) std::printf(" %d", first_guard_aborts);
    std::putchar('\n');
}
