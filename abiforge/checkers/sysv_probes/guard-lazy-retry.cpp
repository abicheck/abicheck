// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cxxabi.h>
#include <dlfcn.h>
#include <mutex>
#include <thread>

namespace {
using Guard = __cxxabiv1::__guard;
std::mutex mutex;
std::condition_variable changed;
thread_local bool owner;
thread_local bool reader;
Guard* active_guard;
bool waiter_entered;
unsigned attempts;
unsigned aborts;
int first_seed, retry_seed;
struct InitializationFailure {};
}

// This caller implements the seed hook imported by the instrumented providers.
extern "C" int fixture_seed_enter(int value) {
    std::unique_lock lock(mutex);
    ++attempts;
    if (owner && attempts == 1) {
        first_seed = value;
        changed.notify_all();
        changed.wait(lock, [] { return waiter_entered; });
        throw InitializationFailure{};
    }
    retry_seed = value;
    return value;
}

extern "C" int __cxa_guard_acquire(Guard* guard) {
    auto acquire = reinterpret_cast<int (*)(Guard*)>(dlsym(RTLD_NEXT, "__cxa_guard_acquire"));
    if (!acquire) std::abort();
    {
        std::lock_guard lock(mutex);
        if (owner) active_guard = guard;
        if (reader && guard == active_guard) {
            waiter_entered = true;
            changed.notify_all();
        }
    }
    return acquire(guard);
}

extern "C" void __cxa_guard_abort(Guard* guard) noexcept {
    auto abort_guard = reinterpret_cast<void (*)(Guard*) noexcept>(dlsym(RTLD_NEXT, "__cxa_guard_abort"));
    if (!abort_guard) std::abort();
    {
        std::lock_guard lock(mutex);
        if (owner && guard == active_guard) ++aborts;
    }
    abort_guard(guard);
}

int main() {
    void* consumer = dlopen("./libconsumer.so", RTLD_LAZY | RTLD_LOCAL);
    if (!consumer || dlsym(RTLD_DEFAULT, "guard_seed")) return 1;
    auto invoke = reinterpret_cast<decltype(&cached)>(dlsym(consumer, "cached"));
    if (!invoke || !dlopen("./liblate.so", RTLD_NOW | RTLD_GLOBAL)) return 2;

    bool threw = false;
    int second = -1;
    std::thread writer([&] {
        owner = true;
        try { (void)invoke(); }
        catch (const InitializationFailure&) { threw = true; }
    });
    {
        std::unique_lock lock(mutex);
        changed.wait(lock, [] { return attempts != 0; });
    }
    std::thread waiter([&] {
        reader = true;
        second = invoke();
    });
    writer.join();
    waiter.join();
    std::printf("%d %d %u %u %d %d %d\n", threw, waiter_entered, attempts, aborts,
                first_seed, retry_seed, second);
}
