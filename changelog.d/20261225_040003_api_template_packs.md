### Fixed

- A function template parameter that became a pack (`T v` to `T... v`) is a risk, not an API break, when the pack provably takes every old call: each replaced parameter has a template parameter of its own, in order, used nowhere else, without a default and without a constraint. A client that tests whether a call with another number of arguments compiles still sees the difference. Every other pack (`f(T, T)` to `f(T, R...)`) stays an API break.
