// Every kind of template argument, each one held by a record of its own.
// The two objects beside this file are this source compiled by
//   clang++-18 -std=c++20 -g -gdwarf-5 -c names.cpp -o full.elf
//   clang++-18 -std=c++20 -g -gdwarf-5 -gsimple-template-names -c names.cpp -o simple.elf
namespace n {
enum Plain { P0, P1 };
enum class Scoped : unsigned char { S0, S1 };
struct Owner { int m; int f(int) const; enum Inner { I0 }; };
inline namespace v1 { struct Versioned {}; }
}
namespace { struct Hidden {}; }
template <class... T> struct Types {};
template <auto... V> struct Values {};
template <template <class...> class T> struct Taker {};
template <class T, int N> struct Mixed { template <class U> struct Nested {}; };
template <class T> void function(T) {}
typedef float V4 __attribute__((vector_size(16)));
using Alias = int;

Types<> t0;
Types<int, unsigned long, long double, bool, char8_t, wchar_t> t1;
Types<int *, const int *, int *const, const volatile int *, int **> t2;
Types<int &, const int &, int &&, void *, const void *> t3;
Types<int[3], const int[2][4], int (*)[3], int (&)[3], int[]> t4;
Types<int(), void(int, char *), int(const char *, ...), int (*)(int), void (&)(int)> t5;
Types<int (*(*)(int))(char), int (*[2])(int)> t6;
Types<int n::Owner::*, int (n::Owner::*)(int) const, void (n::Owner::*)(int) volatile> t7;
Types<void() const, void() &, void() &&, void() const &> t8;
Types<n::Owner, n::Owner::Inner, n::Scoped, Hidden, n::Versioned, Alias> t9;
Types<decltype(nullptr), V4, __int128, _Atomic(int)> t10;
Types<Types<int>, Mixed<char, 3>, Mixed<char, 3>::Nested<int>> t11;
Types<const n::Owner, volatile n::Owner *, const n::Owner &> t12;
Values<> v0;
Values<1, -1, 2u, 3l, -4l, 5ul, 6ll, 7ull> v1;
Values<true, false, (short)3, (unsigned short)4, (signed char)5, (unsigned char)65> v2;
Values<'a', '\0', '\n', '\'', '\\', '\x7f', '\xff', '"'> v3;
Values<L'a', u8'b', u'c', U'd', u'\u20ac', U'\U0001f600'> v4;
Values<n::P1, n::Scoped::S1, n::Owner::I0, (n::Scoped)9> v5;
Taker<Types> k0;
Mixed<const char *, -3> m0;
Mixed<int, 1>::Nested<char *> m1;
void call() { function<int *>(nullptr); function<n::Owner>({}); }
