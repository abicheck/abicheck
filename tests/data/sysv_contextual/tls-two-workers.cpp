// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <future>
#include <thread>

constexpr const char* library = "./libpilot.so";
std::atomic<unsigned> events{0};

void notify_first(unsigned event) {
    events.store(events.load() * 10 + (event == 1 ? 1 : 3));
}

void notify_second(unsigned event) {
    events.store(events.load() * 10 + (event == 1 ? 2 : 3));
}

[[noreturn]] void fail(const char* operation) {
    const char* error = dlerror();
    std::fprintf(stderr, "%s: %s\n", operation, error ? error : "failed");
    std::exit(3);
}

void close_library(void* handle) {
    if (dlclose(handle)) fail("dlclose");
}

int probe() {
    void* handle = dlopen(library, RTLD_NOW | RTLD_LOCAL | RTLD_NOLOAD);
    if (!handle) return 0;
    close_library(handle);
    return 1;
}

int main(int argc, char** argv) {
    if (argc < 2 || argc > 3) return 2;
    const bool second_first = !std::strcmp(argv[1], "second-first");
    if (!second_first && std::strcmp(argv[1], "first-first")) return 2;
    void* handle = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (!handle) fail("dlopen");
    auto arm = reinterpret_cast<decltype(&arm_tls)>(dlsym(handle, "arm_tls"));
    if (!arm) fail("arm_tls");

    std::promise<void> armed[2];
    std::promise<void> finish[2];
    std::thread workers[2];
    Notify callbacks[] = {notify_first, argc == 3 ? nullptr : notify_second};
    for (int i = 0; i < 2; ++i) {
        auto ready = armed[i].get_future();
        auto done = finish[i].get_future();
        workers[i] = std::thread([&, i, done = std::move(done)] {
            arm(callbacks[i]);
            armed[i].set_value();
            done.wait();
        });
        ready.wait();
    }

    close_library(handle);
    const unsigned closed = events.load();
    const int live = probe();
    const int first = second_first ? 1 : 0;
    const int last = 1 - first;
    finish[first].set_value();
    workers[first].join();
    const unsigned joined_first = events.load();
    const int before_first_probe = probe();
    const unsigned after_first_probe = events.load();
    const int remaining = probe();
    finish[last].set_value();
    workers[last].join();
    const unsigned joined_last = events.load();
    const int before_last_probe = probe();
    const unsigned after_last_probe = events.load();
    const int after_final_close = probe();

    void* reopened = dlopen(library, RTLD_NOW | RTLD_LOCAL);
    if (!reopened) fail("reopen");
    auto cookie = reinterpret_cast<decltype(&armed_cookie)>(dlsym(reopened, "armed_cookie"));
    if (!cookie) fail("armed_cookie");
    const unsigned armed_after_reopen = cookie();
    close_library(reopened);

    std::printf("%u %d %u %d %u %d %u %d %u %d %u\n", closed, live, joined_first,
        before_first_probe, after_first_probe, remaining, joined_last,
        before_last_probe, after_last_probe, after_final_close, armed_after_reopen);
}
