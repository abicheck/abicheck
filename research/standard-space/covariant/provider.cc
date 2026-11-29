#include "api.hpp"
static Item obj;
struct Impl : Source { Item* get(bool empty) override { return empty ? nullptr : &obj; } };
extern "C" Source* source() { static Impl impl; return &impl; }
extern "C" Item* item() { return &obj; }
extern "C" Right* expected() { return &obj; }
