// SPDX-License-Identifier: Apache-2.0
// Test-only observer for phase_snapshot.py. The fixture client has no stdout.
// Stream: &_r_debug followed by (id, load bias, VA, length, file-backed bytes)
// per segment. All integers are 64-bit little-endian on this target.
#define _GNU_SOURCE
#include <link.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>

static void emit(const void *bytes, size_t n) {
    const char *p = bytes;
    while (n) {
        ssize_t done = write(STDOUT_FILENO, p, n);
        if (done <= 0) _exit(101);
        p += done;
        n -= (size_t)done;
    }
}

static int visit(struct dl_phdr_info *info, size_t size, void *arg) {
    (void)size;
    (void)arg;
    const char *path = info->dlpi_name;
    const char *name = strrchr(path, '/');
    name = name ? name + 1 : path;
    static const char *const names[] = {
        "", "libleft.so.1", "libright.so.1", "libshared.so.1", "libbefore.so.1"
    };
    size_t id = 0;
    while (id < sizeof(names) / sizeof(names[0]) && strcmp(name, names[id])) ++id;
    if (id == sizeof(names) / sizeof(names[0])) return 0;

    for (size_t i = 0; i < info->dlpi_phnum; ++i) {
        const ElfW(Phdr) *p = &info->dlpi_phdr[i];
        if (p->p_type != PT_LOAD || !p->p_filesz) continue;
        if (!(p->p_flags & PF_R) || p->p_filesz > 16384) _exit(102);
        uint64_t row[] = {id, info->dlpi_addr, p->p_vaddr, p->p_filesz};
        emit(row, sizeof(row));
        emit((const void *)(info->dlpi_addr + p->p_vaddr), p->p_filesz);
    }
    return 0;
}

__attribute__((constructor))
static void snapshot(void) {
    uint64_t debug = (uintptr_t)&_r_debug;
    emit(&debug, sizeof(debug));
    dl_iterate_phdr(visit, NULL);
}
