// SPDX-License-Identifier: Apache-2.0
struct V { long marker; virtual int phase(); };
struct L : virtual V { L(); int phase() override; };
struct R : virtual V { ~R(); int phase() override; };
struct D : L, R { int phase() override; };

using Probe = void (*)(int, V*);
extern "C" L* create(Probe);
extern "C" V* as_v(L*);
extern "C" void destroy(L*);
