// SPDX-License-Identifier: Apache-2.0
// One synchronous command per line. File operations run in the parent between replies.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>

struct Pair { unsigned first, second; };
typedef unsigned (*reader)(const struct Pair *);

static const char *refusal(const char *why) {
    if (!why) return NULL;
    if (strstr(why, "version `TAG_1.0' not found")) return "version";
    if (strstr(why, "undefined symbol: slot, version TAG_1.0")) return "slot";
    if (strstr(why, "undefined symbol: peer, version TAG_1.0")) return "peer";
    fprintf(stderr, "unexpected dlopen failure: %s\n", why);
    return NULL;
}

int main(void) {
    void *handle[] = {NULL, NULL};
    reader call[] = {NULL, NULL};
    const struct Pair p = {7, 11};
    char op[6], id;
    while (scanf("%5s %c", op, &id) == 2) {
        if (id != 'a' && id != 'b') return 1;
        int i = id == 'b';
        if (!strcmp(op, "open") && !handle[i]) {
            handle[i] = dlopen(i ? "libright.so.1" : "libleft.so.1", RTLD_NOW | RTLD_LOCAL);
            if (!handle[i]) {
                const char *why = refusal(dlerror());
                if (!why) return 2;
                puts(why);
            } else {
                call[i] = (reader)dlvsym(handle[i], i ? "read_b" : "read_a", "TAG_1.0");
                if (!call[i]) return 3;
                puts("ok");
            }
        } else if (!strcmp(op, "read") && call[i]) {
            printf("%u\n", call[i](&p));
        } else if (!strcmp(op, "close") && handle[i]) {
            call[i] = NULL;
            if (dlclose(handle[i])) return 4;
            handle[i] = NULL;
            puts("ok");
        } else return 5;
        if (fflush(stdout)) return 6;
    }
    return !feof(stdin) || handle[0] || handle[1];
}
