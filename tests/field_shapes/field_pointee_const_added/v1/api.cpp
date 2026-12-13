#include "api.h"

#include <cstdlib>

extern "C" int uv_cpu_info(uv_cpu_info_t **infos, int *count) {
    *infos = static_cast<uv_cpu_info_t *>(std::calloc(1, sizeof **infos));
    *count = 1;
    return 0;
}
