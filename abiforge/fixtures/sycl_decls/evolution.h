// What a function body reports about its arguments (abiforge/run/sycl_evolution.py).
#pragma once
#include <cstdint>
extern "C" {
void evolution_address(int role, const volatile void *value);
void evolution_integer(int role, std::int64_t value);
void evolution_float(int role, float value);
// The one object that stands for the role in every client.
void *evolution_slot(int role);
}
