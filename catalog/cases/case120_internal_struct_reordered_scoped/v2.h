#ifndef CASE120_H
#define CASE120_H

/* ---- Public API: unchanged ---- */
typedef struct { int x; int y; } Point;
Point translate(Point p, int dx, int dy);

#include "v2_internal.h"

#endif
