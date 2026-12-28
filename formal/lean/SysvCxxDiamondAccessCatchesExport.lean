import AbiLean.SysvCxxExceptions

open AbiLean.SysvCxxDiamondAccessCatches

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let trace := [old.1.toNat, old.2.toNat, new.1.toNat, new.2.toNat,
      handlerValue old, 1, handlerValue new, 1]
    IO.println (String.intercalate "," (s!"{label old}:{label new}" :: toString (!lost e) :: trace.map toString))
