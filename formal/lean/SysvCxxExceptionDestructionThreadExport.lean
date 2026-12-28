import AbiLean.SysvCxxExceptions

open AbiLean.SysvCxxExceptionDestructionThread

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let trace := [thread old, thread new, phase old, phase new].map toString
    IO.println (String.intercalate "," (s!"{label old}:{label new}" :: toString (!broken e) :: trace))
