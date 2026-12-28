// SPDX-License-Identifier: Apache-2.0
#include "api.hpp"
#include <cstdio>

static int values[3];
static int next_stage;
static bool ordered;

static void observe(int stage, V* root) {
    if (stage != next_stage || stage >= 3) {
        ordered = false;
        return;
    }
    values[next_stage++] = root->phase();
}

int main(int argc, char** argv) {
    int first = 0;
    int last = 1;
    if (argc == 2 && argv[1][0] >= '0' && argv[1][0] <= '1' && argv[1][1] == '\0')
        first = last = argv[1][0] - '0';
    else if (argc != 1)
        return 2;
    for (int derived = first; derived <= last; ++derived) {
        next_stage = 0;
        ordered = true;
        exercise(derived, observe);
        if (!ordered || next_stage != 3) return 1;
        std::printf("%d,%d,%d%s", values[0], values[1], values[2],
                    derived < last ? "," : "\n");
    }
}
