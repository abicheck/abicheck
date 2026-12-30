// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <dlfcn.h>
#include <functional>
#include <initializer_list>
#include <thread>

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


ArmRight right_provider;
void forward_right(Notify, void* context) { right_provider(notify, context); }

void work(decltype(&left_arm) left, ArmRight right, Trace& log, bool no_left_callback) {
    if (no_left_callback) right = forward_right;
    const Notify callback = no_left_callback ? nullptr : notify;

    tag = log.expected_tag;
    left(right, callback, &log);
    left(right, callback, &log);
    log.while_alive = log.count;
}

int main(int argc, char**) {
    void* left = dlopen("./libleft.so", RTLD_NOW | RTLD_LOCAL);
    void* right = dlopen("./libright.so", RTLD_NOW | RTLD_LOCAL);
    if (!left || !right) return 2;
    auto arm_left = reinterpret_cast<decltype(&left_arm)>(dlsym(left, "left_arm"));
    auto arm_right = reinterpret_cast<ArmRight>(dlsym(right, "right_arm"));
    if (!arm_left || !arm_right) return 3;


    right_provider = arm_right;
    const bool no_left_callback = argc == 2;
    Trace first{31}, second{47};
    std::thread a(work, arm_left, arm_right, std::ref(first), no_left_callback);
    std::thread b(work, arm_left, arm_right, std::ref(second), no_left_callback);
    a.join();
    b.join();

    if (dlclose(right) || dlclose(left)) return 4;
    for (const Trace* log : {&first, &second})
        std::printf("%u %u %u %u\n",
                    log->while_alive, log->count, log->code, log->wrong_thread);
}
