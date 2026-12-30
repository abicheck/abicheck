// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>
#include <thread>
extern "C" int tls_destroyed();
int main(int argc, char**) {
    int first = -1;
    std::thread worker([&] {
        if (argc > 1) {
            const auto modern = reinterpret_cast<void (*)()>(dlvsym(RTLD_DEFAULT, "_ZTH7cpp_tls", "TLS_INIT_2"));
            if (!modern) std::abort();
            modern();
        }
        first = cpp_tls;
    });
    worker.join();
    std::printf("%d %d\n", first, tls_destroyed());
}
