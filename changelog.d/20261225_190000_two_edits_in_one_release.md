### Fixed

- **A function whose symbol changed reports its other changes too** — when a
  release changes a parameter, a qualifier or the inline namespace of an exported
  function and also its result type, access, `noexcept`, `static`, `inline`,
  `= delete` or a default argument, the report now holds a finding for the second
  change as well. Before, it showed only the old function removed and the new one
  added. The verdict does not change: the removed symbol is the break.
