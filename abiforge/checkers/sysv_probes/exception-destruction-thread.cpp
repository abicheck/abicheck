// SPDX-License-Identifier: Apache-2.0
#include "api.h"
#include <cstdio>
#include <exception>
#include <thread>
#include <utility>
static thread_local bool worker_thread;
static int calls, phase, observed_thread, observed_phase;
static void destroyed() {
    ++calls;
    observed_thread = worker_thread ? 1 : 2;
    observed_phase = phase;
}
int main(int argc, char**) {
    std::exception_ptr original;
    try { entry(destroyed); }
    catch (const Failure&) { original = std::current_exception(); }
    catch (...) { return 1; }
    if (!original || calls != 0) return 2;

    bool caught = false;
    std::thread worker([owned = std::move(original), &caught, argc]() mutable {
        worker_thread = true;
        try { std::rethrow_exception(owned); }
        catch (const Failure& failure) { caught = failure.payload == 17; }
        catch (...) {}
        if (calls != 0) caught = false;
        phase = argc > 1 ? 2 : 1;
        owned = {};
        phase = 2;
        drain(true);
        if (argc > 1) drain(false);
    });
    worker.join();
    phase = 3;
    if (argc == 1) drain(false);
    if (original || !caught || calls != 1) return 3;
    std::printf("%d %d\n", observed_thread, observed_phase);
}
