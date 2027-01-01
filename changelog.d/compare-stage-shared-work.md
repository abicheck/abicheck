### Changed

- **Comparing two large C++ libraries takes less time.** The stages of one
  comparison reuse each side's public surface, template instantiations and
  export accounting instead of deriving them again.
