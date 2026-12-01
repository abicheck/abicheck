#ifndef CASE120_H
#define CASE120_H

/* ---- Public API (exported, header-declared) ---- */
typedef struct { int x; int y; } Point;
Point translate(Point p, int dx, int dy);

#include "v1_internal.h"

#endif
