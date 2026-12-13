### Fixed

- **Umbrella headers that only `#include` C++ headers now parse** — with the
  default castxml backend, a header such as oneDAL's `daal.h` (nothing but
  `#include` lines) was auto-detected as C, and the parse failed on
  `#include <cstddef>` deeper in the include tree unless `compile.lang: c++`
  was set. A C-mode failure on a missing C++ `<cXXX>` standard header now
  triggers the C++ retry, as the clang backend already did.
