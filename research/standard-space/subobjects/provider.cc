#include "api.hpp"
#include <new>
static Both* allocated;
static unsigned trace;
Tail::Tail() = default;
Root::~Root() = default;
const void* Root::virtual_receiver() { return this; }
const void* Both::virtual_receiver() { return this; }
Left::~Left() = default;
Right::~Right() = default;
const void* Right::receiver() { return this; }
const void* Both::receiver() { return this; }
Both::~Both() { trace = 10 * trace + (this == allocated ? 1 : 9); }
void Both::operator delete(void* ptr) noexcept {
    trace = 10 * trace + (ptr == allocated ? 2 : 9);
    ::operator delete(ptr);
}
extern "C" Both* make() { trace = 0; return allocated = new Both(); }
extern "C" Right* right_of(Both* p) { return p; }
extern "C" Root* root_of(Both* p) { return p; }
extern "C" const void* marker_of(Both* p) { return &p->marker; }
extern "C" unsigned events() { return trace; }
extern "C" const void* complete_receiver(Both* p) { return p->receiver(); }
