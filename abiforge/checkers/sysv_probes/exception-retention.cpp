// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <exception>
static unsigned destructions[2];
static bool valid = true;
static void destroyed(unsigned selector) {
    if (selector >= 2) { valid = false; return; }
    ++destructions[selector];
}
static bool probe(unsigned selector, bool& retained) {
    std::exception_ptr primary, copy;
    try {
        entry(selector, destroyed);
    } catch (const Failure& failure) {
        if (failure.selector != selector || failure.on_destroy != destroyed) return false;
        primary = std::current_exception();
        copy = primary;
    } catch (...) { return false; }
    if (!copy || destructions[selector] != 0) return false;
    primary = {};
    if (destructions[selector] != 0) return false;
    copy = {};
    retained = destructions[selector] == 0;
    drain(selector);
    return valid && destructions[selector] == 1;
}

int main(int argc, char**) {
    bool retained = false;
    unsigned selector = argc > 1 ? 0 : 1;
    if (!probe(selector, retained) || destructions[selector] != 1) return 1;
    std::printf("%d\n", retained);
}
