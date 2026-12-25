// The recorder that both libraries and every client of a signature edit share.
//
// Each role has one value for the whole program. A callee reports what it
// received; the verdict compares that with what the client wrote.
#include "evolution.h"
#include <cstdio>
#include <cstring>
#include <sycl/sycl.hpp>

#ifdef EVOLUTION_FAKE
namespace sycl {
inline namespace _V1 {
namespace detail {
template <std::size_t Words> handle<Words>::handle() : words() {}
template <std::size_t Words> handle<Words>::handle(const handle &) : words() {}
template <std::size_t Words> handle<Words> &handle<Words>::operator=(const handle &) { return *this; }
template <std::size_t Words> handle<Words>::~handle() {}
template struct handle<2>;
template struct handle<4>;
}
}
}
#endif

namespace {
constexpr int roles = 32;
// Zero bytes are also an empty std::vector.
alignas(64) unsigned char slots[roles][512];
unsigned seen, wrong, unset;
int extra_address(int role, const volatile void *value) {
    return value != slots[role];
}
void see(int role, bool differs, std::uint64_t bits) {
    seen |= 1u << role;
    if (differs) wrong |= 1u << role;
    if (bits == 0xBADBADBADBADBAD) unset |= 1u << role;
}
}

extern "C" {
void *evolution_slot(int role) { return slots[role]; }
void evolution_address(int role, const volatile void *value) {
    see(role, extra_address(role, value), reinterpret_cast<std::uintptr_t>(value));
}
void evolution_integer(int role, std::int64_t value) {
    see(role, value != 1000 + role, static_cast<std::uint64_t>(value));
}
void evolution_float(int role, float value) {
    see(role, value != 0.5f + static_cast<float>(role), 0);
}

// Fills the integer argument registers, so that an argument that nobody passes
// is recognized.
void evolution_poison() {
#ifdef __x86_64__
    asm volatile("movabs $0xBADBADBADBADBAD, %%rdi\n\tmov %%rdi, %%rsi\n\tmov %%rdi, %%rdx\n\t"
                 "mov %%rdi, %%rcx\n\tmov %%rdi, %%r8\n\tmov %%rdi, %%r9"
                 ::: "rdi", "rsi", "rdx", "rcx", "r8", "r9");
#endif
}

// Returns 0 when every value arrived, 2 when only a default of the old header has
// another value, and 1 otherwise.
//
// written: the roles the client's source gives a value. trusted: the roles that it
// leaves to a default of the old header. known: the roles that the
// old header has at all, or every role for a client that the new header compiled.
int evolution_verdict(unsigned written, unsigned trusted, unsigned known, bool result) {
    const unsigned lost = written & ~seen, changed = written & wrong, added = seen & ~known;
    std::printf("%x %x %x %x %d\n", lost, changed, added, added & unset, result);
    std::fflush(stdout);
    if (lost || changed || added || !result) return 1;
    return trusted & (wrong | ~seen) ? 2 : 0;
}
}
