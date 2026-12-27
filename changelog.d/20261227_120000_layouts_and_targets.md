### Added

- **A layout under the other setting of a macro is compared.** When no build data
  states `__AVX512F__` or a feature macro, the dump measures each public record
  that depends on it both ways. A change that only the other setting shows is
  `layout_build_config_unverified`, a risk. The warning gives both sizes.
- **Sources that lay out one public type differently are named.** A kernel per
  instruction set can give a type two sizes. `compare` warns, and reports
  `layout_build_config_unverified`, a risk, when a new release starts this. The
  dump of such a library used to stop when a header tested the instruction set.

### Fixed

- Headers of a library built with a GNU cross compiler, such as
  `aarch64-linux-gnu-g++`, are read by clang for the target processor and not for
  the host. The build data can name the compiler.
- Several options about one thing on one command line are read as the compiler
  reads them. `-fsanitize=address -fsanitize=undefined` is both sanitizers, and
  only the last `-march=` counts.
- `-std=c++11 -fsized-deallocation` against a C++17 build is no longer a change,
  except for Clang before 19, which leaves the switch off.
- `-moutline-atomics`, `-mbranch-protection=`, `-mstrict-align`, `-mharden-sls=`
  and `-mfix-cortex-a53-835769` are compatible notes. `-ffixed-<register>`, `-fcall-used-<register>` and
  `-fcall-saved-<register>` are risks.
