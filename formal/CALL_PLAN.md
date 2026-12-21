# SysV AMD64 call plans

The aggregate boundary experiment records independent old and new plans in
results.json. Each slot has an argument number (or hidden role), byte offset,
significant width and location. Stack offsets start at the first argument.
Only the named payload, count and tail slots are measured by native markers.
The other slots describe predictions. Compiler classifications are inputs.

The model accepts INTEGER and SSE eightbytes, with padding at the end of
each lane. Values larger than two eightbytes travel in memory. Variadic
plans report the SSE register count, assuming arguments have already been
promoted. No vectors, x87, packed or over-aligned stack values are covered.
