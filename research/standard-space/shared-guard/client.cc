#include "api.hpp"
#include <cstdio>

static unsigned attempts;
extern "C" int attempt() { std::putchar('A'); return ++attempts; }
extern "C" void finish() { std::putchar('D'); }

int main() {
    try { (void)provider(); } catch (int) { std::putchar('R'); }
    int* first = provider();
    int* second = from_plugin();
    std::putchar(first == second ? '1' : '0');
}
