// SPDX-License-Identifier: Apache-2.0
struct V { long marker; virtual int phase(); };
struct L : virtual V { L(); int phase() override; };
struct R : virtual V { int phase() override; };
struct M : L, R { M(); int phase() override; };
struct Q : virtual V { int phase() override; };
struct D : M, Q { D(); int phase() override; };

using Probe = void (*)(int, V*);
extern "C" void exercise(int derived, Probe callback);
