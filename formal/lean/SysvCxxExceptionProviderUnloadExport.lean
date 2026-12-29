import AbiLean.SysvCxxExceptions

open AbiLean.SysvCxxExceptionProviderUnload

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let trace := [resident old, resident new, resetPerformed old, resetPerformed new]
    IO.println (String.intercalate "," (s!"{label old}:{label new}" :: toString (!lost e) :: trace.map (toString ∘ Bool.toNat)))
