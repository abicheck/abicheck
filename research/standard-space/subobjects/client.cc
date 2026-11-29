#include "api.hpp"
#include <cstdio>
int main() {
    Both* p = make();
    Right* r = right_of(p);
    std::printf("%d %d %d %d %d %d ", r == static_cast<Right*>(p),
                r->receiver() == p, complete_receiver(p) == p,
                static_cast<Root*>(r) == root_of(p), &p->marker == marker_of(p), root_of(p)->virtual_receiver() == p);
    delete r;
    std::printf("%u ", events());
    p = make();
    delete root_of(p);
    std::printf("%u", events());
}
