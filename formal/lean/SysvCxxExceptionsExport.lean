import AbiLean.SysvCxxExceptions

open AbiLean.SysvCxxExceptions

def main : IO Unit :=
  edits.forM fun e => do
    let (old, new) := e
    let observations := (observe schedule e).flatMap fun (a, b) => [toString a, toString b]
    IO.println (String.intercalate "," (s!"{label old}:{label new}" :: toString (!broken e) :: observations))
