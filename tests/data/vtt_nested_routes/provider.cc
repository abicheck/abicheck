// SPDX-License-Identifier: Apache-2.0
#include "api.hpp"

static Probe observer;
int V::phase() { return 10; }
int L::phase() { return 20; }
int R::phase() { return 25; }
int M::phase() { return 30; }
int Q::phase() { return 35; }
int D::phase() { return 40; }

L::L() { observer(0, static_cast<V*>(this)); }
M::M() { observer(1, static_cast<V*>(this)); }
D::D() = default;

extern "C" void exercise(int derived, Probe callback) {
    observer = callback;
    if (derived) {
        D object;
        observer(2, static_cast<V*>(&object));
    } else {
        M object;
        observer(2, static_cast<V*>(&object));
    }
}
