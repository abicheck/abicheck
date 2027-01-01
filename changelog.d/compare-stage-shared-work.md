### Changed

- **Comparing two large C++ libraries takes less time.** The stages of one
  comparison resolve each side's public surface, template instantiations and
  export accounting once instead of up to four times.
