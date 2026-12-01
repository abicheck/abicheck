#ifndef CASE118_H
#define CASE118_H

/* ---- Public API (declared in the public header, exported) ---- */
typedef struct { int x; int y; } Point;
Point translate(Point p, int dx, int dy);

#include "v1_internal.h"

#endif
