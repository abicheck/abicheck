#include "api.hpp"
#include <cstdio>
int main() {
    auto* s = source();
    std::printf("%d %d %d\n", s->get(false) == expected(),
                s->get(true) == nullptr, static_cast<Right*>(item()) == expected());
}
