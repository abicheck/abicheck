// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
int main(int argc, char**) {
    if (argc > 1 && own_tls() != 83) return 1;
    volatile int observed = cpp_tls;
    std::printf("%d\n", observed);
}
