### Fixed

- **`--used-by` on a file that is not a readable program exits `64`** — the
  documented code for an unreadable input. It exited `1`, which a CI job also
  receives from a severity gate, so a wrong consumer path looked like an ABI
  finding. The message is unchanged.
