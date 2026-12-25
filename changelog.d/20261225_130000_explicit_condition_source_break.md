### Fixed

- **A changed `explicit(condition)` constructor is now a source break.** `CTOR_EXPLICIT_CONDITION_CHANGED` was `COMPATIBLE_WITH_RISK` even when copy-initialization such as `Box<int> b = 1;` stopped compiling. It is now `API_BREAK`. A condition proven only looser, such as `sizeof(T) > 2` to `sizeof(T) > 4`, stays a risk.
