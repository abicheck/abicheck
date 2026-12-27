### Added

- **Popular build options are read for what they do.** Intel `-xCORE-AVX512`,
  `-xHost` and `/QxCORE-AVX512` are compared as the `-march=` they stand for, and
  the public headers are parsed with that target. Before, abicheck ignored them and
  a type aligned under `__AVX512F__` compared as unchanged. `-ipo` and `/GL` are
  read as LTO. `-fopenmp`, `-qopenmp` and `/openmp` reach the header parse, so a
  type behind `#ifdef _OPENMP` is compared too. A baseline dumped by an earlier
  release has neither: dump it again if your public headers test such macros.
- **One kernel per processor no longer stops a dump.** Sources that include the same
  public header can differ in `-march=`, `-mtune=` or `-flto`. A header that itself
  tests a processor macro is still refused. A processor newer than the compiler
  that reads the headers is replaced by the closest known one, with a warning.
- **Link options are compared.** `-static-libstdc++`, `-static-libgcc`,
  `-static-intel`, `--exclude-libs`, `--gc-sections`, `-z now`, `/LTCG`,
  `/GUARD:CF`, `/DYNAMICBASE`, `/NXCOMPAT` and `/CETCOMPAT` are reported as
  compatible `build_context_changed` findings. `-Bsymbolic` and
  `-Bsymbolic-functions` are a risk. `-fp-model`, `-ax`, `/guard:cf`, `/Qspectre`,
  `/fp:` and `/volatile:` are recorded as compatible changes.
- `-mtune=`, `-f[no-]omit-frame-pointer`, `-mprefer-vector-width=` and other
  options that only change scheduling are now compatible
  `build_context_changed` findings, not `abi_relevant_build_flag_changed`.
