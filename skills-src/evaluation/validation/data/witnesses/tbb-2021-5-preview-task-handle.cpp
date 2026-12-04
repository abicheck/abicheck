// SPDX-License-Identifier: Apache-2.0

// Build against tbb-devel 2021.5.0-h4bd325d_0 with -std=c++17 and link -ltbb.
// Keep that executable and run it with each package's libtbb.so.12 unchanged.
// The 2021.5 runtime throws the preview invalid-handle error and exits 0.
// The 2021.9 runtime no longer handles that exception ID and exits via SIGSEGV.
// The ordinary task-group API does not opt in to this preview entry point.
#define TBB_PREVIEW_TASK_GROUP_EXTENSIONS 1
#include <oneapi/tbb/task_group.h>

#include <cstdio>
#include <exception>
#include <utility>

int main() {
    try {
        tbb::task_group group;
        tbb::task_handle handle;
        group.run(std::move(handle));
        return 2;
    } catch (const std::exception& error) {
        std::puts(error.what());
    }
}
