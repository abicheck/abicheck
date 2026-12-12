#pragma once

// libuv 1.51 -> 1.52: uv_cpu_info_s::model became a pointer to const.
extern "C" {
typedef struct uv_cpu_info_s {
    const char *model;
    int speed;
} uv_cpu_info_t;

int uv_cpu_info(uv_cpu_info_t **infos, int *count);
}
