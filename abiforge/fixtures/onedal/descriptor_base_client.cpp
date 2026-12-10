#include "lib.hpp"
int main() { lib::algo::descriptor<> d(5); return d.get_count() == 5 ? 0 : 1; }
