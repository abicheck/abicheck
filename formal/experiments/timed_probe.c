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

struct Reader {
    void *handle;
    reader call;
};

static int open_reader(struct Reader *r, int right) {
    r->handle = dlopen(right ? "libright.so.1" : "libleft.so.1", RTLD_NOW | RTLD_LOCAL);
    if (!r->handle) {
        const char *why = refusal(dlerror());
        if (!why) return 2;
        puts(why);
        return 0;
    }
    r->call = (reader)dlvsym(r->handle, right ? "read_b" : "read_a", "TAG_1.0");
    if (!r->call) return 3;
    puts("ok");
    return 0;
}

static int command(struct Reader *r, int right, const char *op) {
    if (!strcmp(op, "open") && !r->handle) return open_reader(r, right);
    if (!strcmp(op, "read") && r->call) {
        const struct Pair p = {7, 11};
        printf("%u\n", r->call(&p));
        return 0;
    }
    if (!strcmp(op, "close") && r->handle) {
        r->call = NULL;
        if (dlclose(r->handle)) return 4;
        r->handle = NULL;
        puts("ok");
        return 0;
    }
    return 5;
}

int main(void) {
    struct Reader readers[] = {{NULL, NULL}, {NULL, NULL}};
    char op[6], id;
    while (scanf("%5s %c", op, &id) == 2) {
        if (id != 'a' && id != 'b') return 1;
        int right = id == 'b';
        int status = command(&readers[right], right, op);
        if (status) return status;
        if (fflush(stdout)) return 6;
    }
    return !feof(stdin) || readers[0].handle || readers[1].handle;
}
