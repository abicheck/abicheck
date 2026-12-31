// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <dlfcn.h>

int main() {
    void* consumer = dlopen("./libconsumer.so", RTLD_LAZY | RTLD_LOCAL);
    if (!consumer || dlsym(RTLD_DEFAULT, "guard_seed")) return 1;
    auto invoke = reinterpret_cast<decltype(&cached)>(dlsym(consumer, "cached"));
    if (!invoke) return 2;

    void* competitor = dlopen("./liblate.so", RTLD_NOW | RTLD_GLOBAL);
    if (!competitor || !dlsym(RTLD_DEFAULT, "late_marker")) return 3;
    const int first = invoke();
    const int repeated = invoke();
    std::printf("%d %d\n", first, repeated);
}
