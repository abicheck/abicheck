// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <thread>
static void recorded(void* p) { ++*static_cast<int*>(p); }
int main(int argc, char**) {
    int calls = 0, initial = 0;
    std::thread worker([&] {
        initial = tls_step(argc > 1 ? recorded : nullptr, &calls);
    });
    worker.join();
    std::printf("%d %d %u\n", initial, calls, tls_cleanup_count());
}
