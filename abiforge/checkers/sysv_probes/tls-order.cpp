// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <dlfcn.h>
#include <functional>
#include <initializer_list>
#include <thread>

static bool prime_right;
thread_local unsigned tag = 0;

struct Trace {
    unsigned expected_tag;
    unsigned while_alive = 0;
    unsigned count = 0;
    unsigned code = 0;
    unsigned wrong_thread = 0;
};

void notify(void* opaque, unsigned event) {
    auto& log = *static_cast<Trace*>(opaque);
    ++log.count;
    log.code = 10 * log.code + event;
    log.wrong_thread += tag != log.expected_tag;
}

void work(decltype(&left_arm) left, ArmRight right, Trace& log) {
    tag = log.expected_tag;
    if (prime_right) right(notify, &log);
    left(right, notify, &log);
    left(right, notify, &log);
    log.while_alive = log.count;
}

int main(int argc, char**) {
    prime_right = argc > 1;
    void* left = dlopen("./libleft.so", RTLD_NOW | RTLD_LOCAL);
    void* right = dlopen("./libright.so", RTLD_NOW | RTLD_LOCAL);
    if (!left || !right) return 2;
    auto arm_left = reinterpret_cast<decltype(&left_arm)>(dlsym(left, "left_arm"));
    auto arm_right = reinterpret_cast<ArmRight>(dlsym(right, "right_arm"));
    if (!arm_left || !arm_right) return 3;

    Trace first{31}, second{47};
    std::thread a(work, arm_left, arm_right, std::ref(first));
    std::thread b(work, arm_left, arm_right, std::ref(second));
    a.join();
    b.join();

    if (dlclose(right) || dlclose(left)) return 4;
    for (const Trace* log : {&first, &second})
        std::printf("%u %u %u %u\n",
                    log->while_alive, log->count, log->code, log->wrong_thread);
}
