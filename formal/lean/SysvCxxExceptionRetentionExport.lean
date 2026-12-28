import AbiLean.SysvCxxExceptions

open AbiLean.SysvCxxExceptionRetention

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let observations := (observe schedule e).flatMap fun (a, b) => [toString a.toNat, toString b.toNat]
    IO.println (String.intercalate "," (s!"{label old}:{label new}" :: toString (!broken e) :: observations))
