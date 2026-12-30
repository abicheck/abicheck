// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <future>
#include <link.h>
#include <thread>

constexpr const char* provider = "./libpilot.so";
std::atomic<unsigned> events{0};

void notify(unsigned event) {
    events.store(events.load() * 10 + event);
}

[[noreturn]] void fail(const char* operation) {
    const char* error = dlerror();
    std::fprintf(stderr, "%s: %s\n", operation, error ? error : "failed");
    std::exit(3);
}

void close(void* handle) {
    if (dlclose(handle)) fail("dlclose");
}

Lmid_t namespace_of(void* handle) {
    Lmid_t result;
    if (dlinfo(handle, RTLD_DI_LMID, &result)) fail("dlinfo");
    return result;
}

void* open_provider(Lmid_t ns, int flags) {
    void* handle = dlmopen(ns, provider, RTLD_NOW | RTLD_LOCAL | flags);
    if (!handle) fail("dlmopen provider");
    if (namespace_of(handle) != ns) fail("provider namespace");
    return handle;
}

int probe(Lmid_t ns) {
    void* handle = dlmopen(ns, provider, RTLD_NOW | RTLD_LOCAL | RTLD_NOLOAD);
    if (!handle) return 0;
    if (namespace_of(handle) != ns) fail("probe namespace");
    close(handle);
    return 1;
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    const bool base = !std::strcmp(argv[1], "base");
    const bool nodelete = !std::strcmp(argv[2], "runtime-nodelete");
    if ((!base && std::strcmp(argv[1], "new")) ||
        (!nodelete && std::strcmp(argv[2], "ordinary-open"))) return 2;
    void* anchor = dlmopen(base ? LM_ID_BASE : LM_ID_NEWLM,
                           "./anchor.so", RTLD_NOW | RTLD_LOCAL);
    if (!anchor) fail("dlmopen anchor");
    const Lmid_t ns = namespace_of(anchor);
    if ((ns == LM_ID_BASE) != base) fail("anchor namespace");
    void* handle = open_provider(ns, nodelete ? RTLD_NODELETE : 0);
    void* base_register = dlsym(RTLD_DEFAULT, "__cxa_thread_atexit_impl");
    void* target_register = dlsym(handle, "__cxa_thread_atexit_impl");
    if (!base_register || !target_register) fail("TLS registration lookup");
    const int same_runtime = base_register == target_register;
    auto arm = reinterpret_cast<decltype(&arm_tls)>(dlsym(handle, "arm_tls"));
    if (!arm) fail("arm_tls");

    std::promise<void> armed;
    std::promise<void> finish;
    auto reached_arm = armed.get_future();
    auto reached_finish = finish.get_future();
    std::thread worker([&] {
        arm(notify);
        armed.set_value();
        reached_finish.wait();
    });

    reached_arm.wait();
    close(handle);
    const unsigned after_close = events.load();
    const int live = probe(ns);
    finish.set_value();
    worker.join();
    const unsigned after_join = events.load();
    const int retained = probe(ns);
    const unsigned after_probe = events.load();
    const int final = probe(ns);

    void* reopened = open_provider(ns, 0);
    auto cookie = reinterpret_cast<decltype(&armed_cookie)>(
        dlsym(reopened, "armed_cookie"));
    if (!cookie) fail("armed_cookie");
    const unsigned armed_on_reload = cookie();
    close(reopened);
    close(anchor);
    std::printf("%d %d %d %u %u %d %u %d %u %u\n", ns == LM_ID_BASE, same_runtime,
        live, after_close, after_join, retained, after_probe, final,
        armed_on_reload, events.load());
}
