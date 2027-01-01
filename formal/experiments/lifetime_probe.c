// SPDX-License-Identifier: Apache-2.0
// Run only in the private working directory created by lifetime_native.py.
// The two data files are never mapped executable or loaded as libraries.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "failed at line %d: %s\n", __LINE__, #expr); exit(1); \
} } while (0)

typedef uintptr_t Addr;
enum { PAGE = 4096, FIRST = 8188, SECOND = 8192 };
static const char *const names[] = {"", "live", "alias"};
static const char *const files[] = {"", "a.raw", "b.raw"};
static struct stat source[3];

static int same(const struct stat *a, const struct stat *b) {
    return a->st_dev == b->st_dev && a->st_ino == b->st_ino;
}

static void publish(int key) {
    CHECK(rename(files[key], names[1]) == 0);
    printf("publish 1 %d\n", key);
}

static void alias_path(int src, int dst) {
    CHECK(link(names[src], names[dst]) == 0);
    printf("alias %d %d\n", src, dst);
}

static void erase(int path) {
    CHECK(unlink(names[path]) == 0);
    printf("unlink %d\n", path);
}

static void check_fd(int fd, int key, int links) {
    struct stat s;
    CHECK(fd >= 3 && fstat(fd, &s) == 0 && same(&s, &source[key]));
    CHECK(s.st_size == source[key].st_size && s.st_nlink == (nlink_t)links);
}

static int acquire(int path, int key, int links) {
    int fd = open(names[path], O_RDWR | O_CLOEXEC);
    check_fd(fd, key, links);
    printf("acquire %d %d\n", path, fd);
    return fd;
}

static void release(int fd) {
    CHECK(close(fd) == 0);
    printf("close %d\n", fd);
}

static Addr install(int fd, Addr at, unsigned length, unsigned offset, int mode) {
    void *p = mmap((void *)at, length, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | mode, fd, offset);
    CHECK(p != MAP_FAILED && (!at || (Addr)p == at));
    printf("map %d %" PRIuPTR " %u %u\n", fd, (Addr)p, length, offset);
    return (Addr)p;
}

static void remove_pages(Addr at, unsigned length) {
    CHECK(munmap((void *)at, length) == 0);
    printf("unmap %" PRIuPTR " %u\n", at, length);
}

static void observe(Addr at, unsigned expected) {
    unsigned value = *(volatile unsigned char *)at;
    CHECK(value == expected);
    printf("read %" PRIuPTR " %u\n", at, value);
}

static void pair(Addr at, unsigned x, unsigned y) {
    for (unsigned i = 0; i < 4; ++i) observe(at + i, (x >> (8*i)) & 255);
    for (unsigned i = 0; i < 4; ++i) observe(at + 4 + i, (y >> (8*i)) & 255);
}

static void backing(int fd, unsigned off, unsigned expected) {
    unsigned char x;
    CHECK(pread(fd, &x, 1, off) == 1 && x == expected);
}

static void change(int fd, unsigned off, unsigned char value) {
    CHECK(pwrite(fd, &value, 1, off) == 1);
    backing(fd, off, value);
    printf("write %d %u %u\n", fd, off, (unsigned)value);
}

static void detach(Addr at, unsigned char value) {
    *(volatile unsigned char *)at = value;
    printf("store %" PRIuPTR " %u\n", at, (unsigned)value);
    observe(at, value);
}

static Addr reservation(int fd, unsigned x, unsigned y) {
    // Only read file offsets below 12288, even in the larger reservation.
    Addr p = install(fd, 0, 4 * PAGE, 0, 0);
    pair(p + FIRST, x, y);
    // MAP_FIXED is confined to our own just-created reservation.
    install(fd, p + PAGE, 3 * PAGE, 0, MAP_FIXED);
    observe(p, 127);
    observe(p + PAGE, 127);
    pair(p + PAGE + FIRST, x, y);
    return p;
}

static Addr expected_fault;
static void denied(int sig, siginfo_t *info, void *context) {
    (void)context;
    _exit(sig == SIGSEGV && info->si_code == SEGV_MAPERR &&
          (Addr)info->si_addr == expected_fault ? 0 : 99);
}

static void fault(Addr at) {
    // The parent never touches the gap. Require the exact address and code.
    pid_t child = fork();
    CHECK(child >= 0);
    if (child == 0) {
        struct rlimit limit = {0, 0};
        struct sigaction action;
        memset(&action, 0, sizeof(action));
        expected_fault = at;
        action.sa_sigaction = denied;
        action.sa_flags = SA_SIGINFO;
        if (setrlimit(RLIMIT_CORE, &limit) || sigemptyset(&action.sa_mask) ||
            sigaction(SIGSEGV, &action, NULL)) _exit(97);
        __asm__ volatile("movb (%0), %%al" : : "r"(at) : "rax", "memory");
        _exit(98);
    }
    int status;
    CHECK(waitpid(child, &status, 0) == child && WIFEXITED(status) && !WEXITSTATUS(status));
    printf("fault %" PRIuPTR "\n", at);
}

int main(void) {
    CHECK(sysconf(_SC_PAGESIZE) == PAGE);
    for (int i = 1; i <= 2; ++i) {
        CHECK(lstat(files[i], &source[i]) == 0 && S_ISREG(source[i].st_mode));
        CHECK(source[i].st_nlink == 1 && source[i].st_size > 3 * PAGE);
    }
    CHECK(!same(&source[1], &source[2]));
    publish(1);
    alias_path(1, 2);
    int original = acquire(1, 1, 2);
    int kept = dup(original);
    CHECK(kept != original);
    check_fd(kept, 1, 2);
    printf("dup %d %d\n", original, kept);
    Addr a = reservation(original, 7, 11);
    Addr left = a + PAGE + FIRST;

    publish(2);
    check_fd(kept, 1, 1);
    release(original);
    int current = acquire(1, 2, 1);
    CHECK(current == original);
    int via_link = acquire(2, 1, 1);
    Addr b = reservation(current, 6, 27);
    Addr right = b + PAGE + FIRST;
    Addr view = install(via_link, 0, 2 * PAGE, PAGE, 0);
    Addr clean = view + FIRST - PAGE;
    pair(clean, 7, 11);
    pair(left, 7, 11);

    // A private store changes just a neighbor, but detaches the entire page.
    observe(left - 4, 0);
    detach(left - 4, 41);
    backing(kept, FIRST - 4, 0);
    observe(clean - 4, 0);
    change(via_link, FIRST, 9);
    change(kept, SECOND, 31);
    pair(left, 7, 31);
    pair(clean, 9, 31);
    pair(right, 6, 27);
    observe(left + 8, 0);
    detach(left + 8, 42);
    backing(via_link, SECOND + 4, 0);
    change(kept, SECOND, 13);
    pair(left, 7, 31);
    pair(clean, 9, 13);
    change(kept, FIRST, 7);
    change(via_link, SECOND, 11);
    pair(clean, 7, 11);
    pair(left, 7, 31);

    // Replace the first word's page with B, keeping A's private second page.
    remove_pages(a + 2 * PAGE, PAGE);
    observe(a + PAGE, 127);
    observe(left + 4, 31);
    fault(left);
    install(current, a + 2 * PAGE, PAGE, PAGE, MAP_FIXED_NOREPLACE);
    pair(left, 6, 31);
    change(current, FIRST, 8);
    observe(left, 8);
    observe(right, 8);
    observe(clean, 7);
    change(current, FIRST, 6);
    // Discard both mappings in the upper half of our window and restore A.
    install(kept, a + 2 * PAGE, 2 * PAGE, PAGE, MAP_FIXED);
    pair(left, 7, 11);
    observe(left - 4, 0);
    observe(left + 8, 0);

    erase(1);
    check_fd(current, 2, 0);
    alias_path(2, 1);
    release(current);
    int restored = acquire(1, 1, 2);
    CHECK(restored == current);
    backing(restored, FIRST, 7);
    erase(2);
    erase(1);
    check_fd(restored, 1, 0);
    release(via_link);
    release(kept);
    release(restored);
    pair(left, 7, 11);
    pair(right, 6, 27);
    pair(clean, 7, 11);
    remove_pages(view, 2 * PAGE);
    remove_pages(b, 4 * PAGE);
    remove_pages(a, 4 * PAGE);
    CHECK(fflush(stdout) == 0);
    return 0;
}
