// SPDX-License-Identifier: Apache-2.0
#include "api.hpp"

static Probe observer;
int V::phase() { return 10; }
int L::phase() { return 20; }
int R::phase() { return 40; }
int D::phase() { return 30; }

L::L() { observer(0, static_cast<V*>(this)); }
R::~R() { observer(1, static_cast<V*>(this)); }

extern "C" L* create(Probe callback) {
    observer = callback;
    return new D;
}
extern "C" V* as_v(L* p) { return static_cast<V*>(p); }
extern "C" void destroy(L* p) { delete static_cast<D*>(p); }
