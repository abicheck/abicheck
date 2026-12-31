// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>
#include <exception>
#include <link.h>

constexpr char library[] = "./libpilot.so";
static unsigned destructions;
static void destroyed() { ++destructions; }

static int contains_base(dl_phdr_info* info, size_t, void* data) {
    return info->dlpi_addr == *static_cast<ElfW(Addr)*>(data);
}

int main(int argc, char**) {
    void* original = dlopen(library, RTLD_NOW | RTLD_LOCAL | (argc > 1 ? RTLD_NODELETE : 0));
    if (!original) return 1;
    auto raise = reinterpret_cast<decltype(&entry)>(dlsym(original, "entry"));
    link_map* map = nullptr;
    if (!raise || dlinfo(original, RTLD_DI_LINKMAP, &map) != 0 || !map) return 2;
    ElfW(Addr) original_base = map->l_addr;

    std::exception_ptr pending;
    try { raise(destroyed); }
    catch (...) { pending = std::current_exception(); }
    if (!pending || destructions != 0) return 3;

    if (dlclose(original) != 0 || destructions != 0) std::_Exit(4);
    const bool mapped = dl_iterate_phdr(contains_base, &original_base) != 0;
    void* probe = dlopen(library, RTLD_NOW | RTLD_NOLOAD);
    if (mapped != (probe != nullptr)) std::_Exit(5);
    if (!mapped) {
        // Destroying the exception here could jump into an unmapped DSO.
        // Report the failed lifetime promise without unwinding this frame.
        std::puts("0 0");
        if (std::fflush(stdout) != 0) std::_Exit(6);
        std::_Exit(0);
    }

    pending = {};
    if (destructions != 1 || dlclose(probe) != 0) return 7;
    std::puts("1 1");
}
