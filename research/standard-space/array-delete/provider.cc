#include "api.hpp"
#include <cstdlib>
#include <cstdint>
extern "C" void record(unsigned, unsigned long, unsigned long, unsigned long, int);

static void* allocation;
static std::uintptr_t first;
static unsigned destroyed;
static std::uintptr_t offsets[3];
void* Item::operator new[](size_t bytes) {
    return allocation = ::operator new[](bytes);
}
Item::~Item() {
    if (destroyed < 3) offsets[destroyed] = reinterpret_cast<std::uintptr_t>(this) - first;
    ++destroyed;
}
void Item::operator delete[](void* p) noexcept {
    record(destroyed,
                offsets[0], offsets[1], offsets[2], p == allocation);
    ::operator delete[](p);
}
extern "C" Item* make() {
    Item* items = new Item[3];
    first = reinterpret_cast<std::uintptr_t>(items);
    return items;
}
