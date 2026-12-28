// SPDX-License-Identifier: Apache-2.0
#include "api.hpp"
#include <new>

static unsigned long events;
static void* placement;
static void* allocated;
static std::size_t size;
static bool freed_complete;

#ifdef VCALL_WITNESS
static void* pair_storage;
static D* pair_objects[2];
static unsigned receiver;
static void* delete_receiver;

extern "C" R* make_adjustment_pair() {
    static_assert(sizeof(D) == 16);
    receiver = 0;
    delete_receiver = nullptr;
    pair_storage = ::operator new(2 * sizeof(D));
    pair_objects[0] = new (pair_storage) D;
    pair_objects[1] = new (static_cast<char*>(pair_storage) + sizeof(D)) D;
    return pair_objects[0];
}

extern "C" unsigned adjustment_receiver() { return receiver; }

extern "C" bool release_adjustment_pair(unsigned destroyed) {
    if (destroyed == 0 || destroyed > 2 || receiver != destroyed) return false;
    if (delete_receiver && (delete_receiver != pair_objects[destroyed - 1] || size != sizeof(D))) {
        return false;
    }
    pair_objects[2 - destroyed]->D::~D();
    ::operator delete(pair_storage);
    pair_storage = nullptr;
    return true;
}
#endif

static void step(unsigned event) { events = events * 10 + event; }

P::~P() { step(1); }
R::~R() { step(2); }
D::~D() {
#ifdef VCALL_WITNESS
    if (pair_storage) receiver = this == pair_objects[0] ? 1 : this == pair_objects[1] ? 2 : 0;
#endif
    step(3);
}
void D::operator delete(void* address, std::size_t length) noexcept {
#ifdef VCALL_WITNESS
    if (pair_storage) {
        delete_receiver = address;
        size = length;
        return;
    }
#endif
    step(4);
    size = length;
    freed_complete = address == allocated;
    ::operator delete(address);
}

// All four routines are present in every build. The fixture changes only the
// target of each secondary destructor slot.
static D* complete_object(R* right) noexcept {
#ifdef VIRTUAL_SECONDARY
    return dynamic_cast<D*>(right);
#else
    return static_cast<D*>(right);
#endif
}

extern "C" __attribute__((visibility("hidden"), used))
void complete_alternate(R* right) noexcept {
    step(5);
    complete_object(right)->D::~D();
}

extern "C" __attribute__((visibility("hidden"), used))
void deleting_alternate(R* right) noexcept {
    step(6);
    delete complete_object(right);
}

extern "C" __attribute__((visibility("hidden"), used))
void complete_equivalent(R* right) noexcept {
    complete_object(right)->D::~D();
}

extern "C" __attribute__((visibility("hidden"), used))
void deleting_equivalent(R* right) noexcept {
    delete complete_object(right);
}

extern "C" R* make_placement() {
    placement = ::operator new(sizeof(D));
    return new (placement) D;
}
extern "C" R* make_secondary() {
    auto* object = new D;
    allocated = object;
    return object;
}
extern "C" P* make_primary() {
    auto* object = new D;
    allocated = object;
    return object;
}
extern "C" void release_placement() { ::operator delete(placement); }
extern "C" void reset_trace() { events = 0; size = 0; freed_complete = false; }
extern "C" unsigned long trace() { return events; }
extern "C" std::size_t deletion_size() { return size; }
extern "C" bool complete_address_freed() { return freed_complete; }
