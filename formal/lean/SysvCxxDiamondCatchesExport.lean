import AbiLean.SysvCxxExceptions

open AbiLean.SysvCxxDiamondCatches

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let trace := [old.1.toNat, old.2.toNat, new.1.toNat, new.2.toNat,
      handlerValue old, (unambiguous old).toNat, handlerValue new, (unambiguous new).toNat]
    IO.println (String.intercalate "," (s!"{label old}:{label new}" :: toString (!lost e) :: trace.map toString))
