#pragma once

#include <cstddef>
#include <string>

// Expand the wheel's X-macro list as in ISHMEM's env_utils.h.
#define ISHMEMI_ENV_DEF(NAME, KIND, DEFAULT, SHORT_DESC) KIND NAME;
