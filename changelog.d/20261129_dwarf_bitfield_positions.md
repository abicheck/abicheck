### Fixed

- Report the correct bit position for fields described by legacy DWARF high-order bit offsets on little-endian ELF targets. This corrects old/new offset values when a bit-field changes width or follows a zero-width barrier.
