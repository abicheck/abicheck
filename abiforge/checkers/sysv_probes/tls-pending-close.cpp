// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <condition_variable>
#include <cstdio>
#include <dlfcn.h>
#include <mutex>
#include <thread>

constexpr char library[] = "./libpilot.so";
unsigned events;

void notify(unsigned event) {
    unsigned current = __atomic_load_n(&events, __ATOMIC_RELAXED);
    __atomic_store_n(&events, 10 * current + event, __ATOMIC_RELAXED);
}

unsigned trace() { return __atomic_load_n(&events, __ATOMIC_RELAXED); }

int still_loaded() {
    void* probe = dlopen(library, RTLD_NOW | RTLD_NOLOAD);
    if (!probe) return 0;
    return dlclose(probe) == 0 ? 1 : -1;
}

int main(int argc, char**) {
    void* handle = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (!handle) return 2;

    void* extra = argc == 2 ? dlopen(library, RTLD_NOW | RTLD_LOCAL) : nullptr;
    if (argc == 2 && !extra) return 5;
    auto arm = reinterpret_cast<decltype(&arm_tls)>(dlsym(handle, "arm_tls"));
    if (!arm) return 3;

    std::mutex mutex;
    std::condition_variable condition;
    bool armed = false;
    bool finish = false;
    std::thread worker([&] {
        arm(nullptr);
        std::unique_lock lock(mutex);
        armed = true;
        condition.notify_one();
        condition.wait(lock, [&] { return finish; });
    });

    {
        std::unique_lock lock(mutex);
        condition.wait(lock, [&] { return armed; });
    }
    const int close_result = dlclose(handle);
    const unsigned closed = trace();
    const int live = still_loaded();
    {
        std::lock_guard lock(mutex);
        finish = true;
    }
    condition.notify_one();
    worker.join();

    if (extra && dlclose(extra)) return 6;
    const unsigned joined = trace();
    const int retained = still_loaded();
    const unsigned probed = trace();
    const int final = still_loaded();
    if (close_result != 0 || live < 0 || retained < 0 || final < 0) return 4;
    std::printf("%d %u %u %d %u %d\n", live, closed, joined, retained, probed, final);
}
