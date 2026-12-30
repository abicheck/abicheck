// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
int main() {
    const int result = cached();
    if (cached() != result) return 1;
    std::printf("%d\n", result);
}
