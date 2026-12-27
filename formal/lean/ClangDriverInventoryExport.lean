import AbiLean.ClangDriverInventory

open AbiLean.ClangDriverInventory

def main : IO Unit :=
  rows.forM fun (spelling, disposition) =>
    let label := match disposition with
      | .linked => "linked"
      | .driverLimit => "driver-limit"
      | .linkLimit => "link-limit"
    IO.println s!"{spelling}\t{label}"
