### Fixed

- **A changed record no longer hides an independent signature break** — with
  `R` changed, `use(R *)` becoming `use(R **)` or `f(R *)` gaining a parameter
  was folded into the record's finding. A finding is now folded only when the
  record's own edit explains it. That includes a
  function whose template parameter moved with the target of a typedef, but not
  one whose parameter moved to another namespace.
- **A constructor or RTTI export present on both sides is not added or
  removed** — debug information names one of a constructor's two symbols and no
  class metadata. A debug build compared with its stripped copy read as
  `BREAKING`, and a new virtual base read as an added constructor. The
  comparison now checks the other side's export table.
- **An inline constructor dropped by an optimized rebuild is not a break** —
  the same source built at `-O0` and `-O2` exited 4 while both files existed
  and 0 from stored snapshots. An out-of-line constructor that loses its
  export still breaks, also when another declared constructor is still
  exported, and `--contract exports` still reports every lost export. A variadic constructor is told from one without `...`.
- **A packed record that stays packed reports no packing change** — with debug
  information alone, reordering the members of a packed record could read as
  `packed -> standard`. A side whose layout does not show its packing is now
  declined, and so is a change whose name fits several records unless each shows
  it.
