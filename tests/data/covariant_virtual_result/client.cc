// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>

int main() {
    View* v = factory();
    if (v->other() != 77) return 2;
    Token* result = v->select(false);
    if (!result) return 1;
    const unsigned value = result->token();
    const bool preserved = v->select(true) == nullptr;
    std::printf("%u %u\n", value, static_cast<unsigned>(preserved));
}
