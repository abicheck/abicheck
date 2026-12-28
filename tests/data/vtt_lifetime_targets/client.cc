// SPDX-License-Identifier: Apache-2.0
#include "api.hpp"
#include <cstdio>

static int phases[2] = {-1, -1};
static int counts[2];
static void observe(int stage, V* root) {
    phases[stage] = root->phase();
    ++counts[stage];
}

int main() {
    L* left = create(observe);
    const int complete = as_v(left)->phase();
    destroy(left);
    if (counts[0] != 1 || counts[1] != 1) return 1;
    std::printf("%d,%d,%d\n", phases[0], complete, phases[1]);
}
