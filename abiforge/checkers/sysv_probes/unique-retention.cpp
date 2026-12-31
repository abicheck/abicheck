// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <cstring>
#include <dlfcn.h>

constexpr char library[] = "./libpilot.so";
constexpr char symbol[] = "_ZN7CounterILi7EE5valueE";

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    const bool lookup = std::strcmp(argv[1], "lookup") == 0;
    if (!lookup && std::strcmp(argv[1], "load-only") != 0) return 2;
    constexpr int mode = RTLD_NOW | RTLD_LOCAL;
    void* original = dlopen(library, mode);
    if (!original) return 3;
    int before = 0;
    if (lookup) {
        auto value = static_cast<decltype(Counter<7>::value)*>(dlsym(original, symbol));
        if (!value) return 4;
        before = *value;
        *value = 43;
    }
    if (dlclose(original) != 0) return 5;
    void* probe = dlopen(library, mode | RTLD_NOLOAD);
    const bool retained = probe != nullptr;
    if (probe && dlclose(probe) != 0) return 6;

    void* reopened = dlopen(library, mode);
    if (!reopened) return 7;
    const auto value = static_cast<const decltype(Counter<7>::value)*>(dlsym(reopened, symbol));
    if (!value) return 8;
    const int after = *value;
    if (dlclose(reopened) != 0) return 9;
    std::printf("%d %d %d\n", before, retained, after);
}
