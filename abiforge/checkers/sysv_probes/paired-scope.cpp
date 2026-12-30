// SPDX-License-Identifier: Apache-2.0
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <link.h>

namespace left_api {
#include "left.h"
}
namespace right_api {
#include "right.h"
}

#if defined(GUARD)
static int first_init() { return 17; }
static int second_init() { return 29; }
#endif

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    const char* schedule = argv[1];
    const int local = RTLD_NOW | RTLD_LOCAL;
    const int global = RTLD_NOW | RTLD_GLOBAL;
    const auto load_third = [global] { return dlopen("./libthird.so", global); };
    if (!std::strcmp(schedule, "third-first") && !load_third()) return 2;

    void* left;
    void* right;
    if (!std::strcmp(schedule, "namespace")) {
        // The paired bridge lists the two providers as dependencies.
        left = right = dlmopen(LM_ID_NEWLM, "./bridge.so", local);
    } else {
        left = dlopen("./libleft.so", local);
        if (!left) return 3;
        if (!std::strcmp(schedule, "between") && !load_third()) return 2;
        if (!std::strcmp(schedule, "promote") &&
            dlopen("./libleft.so", global | RTLD_NOLOAD) != left) return 4;
        right = dlopen("./libright.so", local);
    }
    if (!left || !right) return 5;
    Lmid_t left_id, right_id;
    if (dlinfo(left, RTLD_DI_LMID, &left_id) || dlinfo(right, RTLD_DI_LMID, &right_id) ||
        left_id != right_id) return 6;

#if defined(GUARD)
    auto get_left = reinterpret_cast<decltype(&left_api::left_value)>(dlsym(left, "left_value"));
    auto get_right = reinterpret_cast<decltype(&right_api::right_value)>(dlsym(right, "right_value"));
    if (!get_left || !get_right) return 7;
    int* a = get_left(first_init);
    const int initial = *a;
    int* b = get_right(second_init);
    std::printf("%d %d %d %d\n", a == b, initial, *a, *b);
#else
#if defined(COUNTER)
    auto get_left = reinterpret_cast<decltype(&left_api::left_counter)>(dlsym(left, "left_counter"));
    auto get_right = reinterpret_cast<decltype(&right_api::right_counter)>(dlsym(right, "right_counter"));
#else
    auto get_left = reinterpret_cast<decltype(&left_api::left_tls)>(dlsym(left, "left_tls"));
    auto get_right = reinterpret_cast<decltype(&right_api::right_tls)>(dlsym(right, "right_tls"));
#endif
    if (!get_left || !get_right) return 7;
    int* a = get_left();
    int* b = get_right();
    const int before_a = *a, before_b = *b;
    *a = 41;
    *b = 59;
    std::printf("%d %d %d %d %d\n", a == b, before_a, before_b, *a, *b);
#endif
}
