"""Itanium secondary-base conversions and covariant return through the same slot."""


def adjustment_library(words: int) -> tuple[str, str]:
    header = f"""
struct Left {{ virtual int tag(); long payload[{words}]; }};
struct Right {{ virtual Right* target(bool); }};
struct Both : Left, Right {{ Both* target(bool) override; }};
extern "C" Both* whole();
extern "C" Right* receiver();
extern "C" Right* expected_target();
"""
    body = """
static Both origin, destination;
int Left::tag() { return 1; }
Right* Right::target(bool) { return nullptr; }
Both* Both::target(bool enabled) {
    return enabled && this == &origin ? &destination : nullptr;
}
Both* whole() { return &origin; }
Right* receiver() { return &origin; }
Right* expected_target() { return &destination; }
"""
    return header, body


ADJUSTMENT_CLIENT = """
#include "api.hpp"
#include <cstdio>
int main() {
    Right* p = receiver();
    Right* target = expected_target();
    std::printf("%d %d %d %d %d", static_cast<Right*>(whole()) == p,
                p->target(true) == target, p->target(false) == nullptr,
                static_cast<void*>(p) != static_cast<void*>(whole()), p != target);
}
"""
