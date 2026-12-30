// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <array>
#include <cstdio>

static std::array<int, 3> values;
static unsigned next;
static bool ordered = true;

static void observe(int stage, V* root) {
    if (!root || stage < 0 || static_cast<unsigned>(stage) != next || next >= values.size()) {
        ordered = false;
        return;
    }
    values[next++] = root->phase();
}

int main() {
    exercise(1, observe);
    if (!ordered || next != values.size()) return 1;
    std::printf("%d %d %d\n", values[0], values[1], values[2]);
}
