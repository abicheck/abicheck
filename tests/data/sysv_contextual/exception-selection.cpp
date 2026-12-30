// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
void cleanup(int) {}
int main(int argc, char**) {
    int result = 0;
    try { entry(cleanup); }
    catch (const Failure& error) { result = error.code(); }
    catch (const Alternative& error) { result = argc > 1 ? 0 : error.code(); }
    std::printf("%d\n", result);
}
