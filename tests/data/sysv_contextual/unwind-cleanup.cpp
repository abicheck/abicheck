// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <exception>
static int calls, token, phase;
void cleanup(int value) {
    ++calls;
    token = value;
    phase = std::uncaught_exceptions();
}
int main(int argc, char**) {
    int result = 0;
    try { entry(cleanup); }
    catch (const Failure& error) { result = error.code(); }
    std::printf("%d %d %d\n", result, calls, token);
    if (argc > 1) std::printf("%d\n", phase);
}
